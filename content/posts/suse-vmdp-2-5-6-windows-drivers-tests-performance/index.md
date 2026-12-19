---
title: "SUSE VMDP 2.5.6: faster Windows disks on SUSE Virtualization, and the tests behind them"
date: 2026-12-18
draft: false
tags: ["harvester", "suse-virtualization", "kubevirt", "windows", "vmdp", "virtio", "storage", "performance", "testing", "suse", "virtualization"]
summary: "SUSE VMDP 2.5.6 merges eleven driver fixes for Windows guests: a deeper request queue for the virtio-blk driver, correct error reporting for write-through writes, failover-cluster support for virtio-scsi and more. Here is what changed, the new test suite that checks it, and a benchmark against the 2.5.5 drivers SUSE Virtualization ships today."
images: ["og.jpg"]
---

![Infographic: SUSE VMDP 2.5.6, faster Windows disks on SUSE Virtualization, with the SUSE chameleon and Harvey the mascot, in his miner's hard hat and safety gear, stand next to a Windows Server guest, a VMDP 2.5.5 vs 2.5.6 chart of faster random reads and writes, and a test-suite panel that reads PASSED with zero lost writes](vmdp-2-5-6-hero.jpg)

**TL;DR**

- **SUSE VMDP 2.5.6 is released.** VMDP (Virtual Machine Driver Pack) is SUSE's set of
  Windows drivers for KVM guests. Its [community release](https://github.com/SUSE/vmdp/releases/tag/v2.5.6)
  brings eleven fixes to the disk, SCSI and
  network drivers: `pvvxblk` 2.6.0.30, `pvvxscsi` 1.0.1.20 and `pvvxnet` 2.6.1.52.
- **Random reads and writes are faster.** On the same VM, disk and host, 4K random reads
  went from 71k to 105k IOPS (+46%) with the default settings and from 111k to **249k IOPS
  (+124%)** with multi-queue and four I/O threads. Write-through random writes went from 37k
  to 59k IOPS (+57%). Single-request latency stays the same.
- **Fixes for data safety and correctness:** a failed write-through write is now
  reported as failed, a bus reset completes every request exactly once, disks report a
  unique identity, and a full request ring can no longer overwrite a request in flight.
- **Windows failover clusters work with virtio-scsi.** `pvvxscsi` now reports the SAS bus
  type and passes reservation conflicts back to Windows, so Windows Server Failover
  Clustering (WSFC) accepts shared disks. VMDP 2.5.5, which SUSE Virtualization ships today,
  does not have this fix.
- **A new test suite checks all of it.** About 60 checks per run inside Windows, plus crash
  tests (power loss, reset, pause, backup freeze, live migration) on KubeVirt and on plain
  QEMU/KVM. Release 2.5.6 passed 254 checks with 0 driver failures, and 0 of 139,879
  confirmed writes were lost.
- **Update, 2026-12-18: tested on all six supported Windows versions.** Server 2016, 2019,
  2022 and 2025 and Windows 10 and 11 each passed all 50 checks after upgrading to the
  published 2.5.6 drivers (Server 2022 after adding the QEMU guest agent), with 0 of
  173,076 confirmed writes lost. With the Community ISO,
  Server 2016 needs test-signing mode. See
  [Results on every Windows version](#results-on-every-windows-version).

Windows VMs on SUSE Virtualization (Harvester) use VMDP for their virtio disk, SCSI and
network devices. In December I compared VMDP with the upstream `viostor` driver from the
virtio-win project, and VMDP's disk driver turned out to cap its request queue at a
fraction of what the virtual disk can take. Fixing that led to a closer look at the whole
driver: error handling, bus resets, SCSI answers, resize events. Julien Niedergang on the
VMDP team reviewed and merged the fixes, added his own, and published
[release 2.5.6](https://github.com/SUSE/vmdp/releases/tag/v2.5.6) on 2026-12-18.

![Four result tiles: random reads +124% with multi-queue and 4 I/O threads (111k to 249k IOPS); write-through random writes +57% with default settings (37k to 59k IOPS); 254 test checks passed with 0 driver failures; 0 of 139,879 confirmed writes lost](results-at-a-glance.svg)

## What changed in 2.5.6

All of these are merged in [SUSE/vmdp](https://github.com/SUSE/vmdp) through the
[release pull request #20](https://github.com/SUSE/vmdp/pull/20).

| Pull request | Driver | What it fixes, in plain words |
|---|---|---|
| [#9](https://github.com/SUSE/vmdp/pull/9) | pvvxblk | Tells Windows the real queue size of every virtio queue, so Windows sends many more requests at once. This is the main performance change. |
| [#10](https://github.com/SUSE/vmdp/pull/10) | pvvxblk | A write that must reach the disk before it is acknowledged (FUA, "force unit access", used by databases for their logs) is no longer reported as successful when the disk failed it. |
| [#11](https://github.com/SUSE/vmdp/pull/11) | pvvxblk | Windows can turn the disk's write cache off and on, and the setting is sent to the host. |
| [#12](https://github.com/SUSE/vmdp/pull/12) | pvvxblk | Rejects a SCSI command it does not support (GET LBA STATUS) instead of answering it badly, which fixes the ReTrim error 40004 in "Optimize Drives". |
| [#13](https://github.com/SUSE/vmdp/pull/13) | pvvxblk | Every disk reports a unique identifier (VPD page 83), and the driver never returns more data than Windows asked for. |
| [#14](https://github.com/SUSE/vmdp/pull/14) | pvvxblk, pvvxscsi | Keeps the queue count when the disk configuration changes, and handles resize events on devices with a single interrupt. |
| [#15](https://github.com/SUSE/vmdp/pull/15) | pvvxblk | Reports physical block size, alignment and thin provisioning in READ CAPACITY(16), so 4K-sector disks are seen as 4K. |
| [#18](https://github.com/SUSE/vmdp/pull/18) | virtio (shared) | Never adds a request to a full ring. With the deeper queue from #9, a full ring could otherwise overwrite a request still in flight. |
| [#3](https://github.com/SUSE/vmdp/pull/3) | pvvxblk | Completes every outstanding request exactly once when Windows resets the bus. Testing found a case where a request was completed twice and the disk hung; that is fixed in the merged version. |
| [#4](https://github.com/SUSE/vmdp/pull/4) | all | Builds the drivers with `/CETCOMPAT`, Windows' hardware protection against hijacked return addresses. |
| [#8](https://github.com/SUSE/vmdp/pull/8) | pvvxnet | The network driver keeps sending after a send error or a link flap. |

### Failover clusters: the earlier persistent reservation fix

In November I wrote about
[Windows failover clusters on shared SAN disks](/posts/wsfc-sql-fci-shared-san-luns-suse-virtualization/).
Two VMDP problems blocked them: `pvvxscsi` reported the parallel SCSI bus type, which
WSFC refuses ("Disk bus type does not support clustering"), and it reported success when
the storage array answered a reservation request with RESERVATION CONFLICT. SUSE
fixed both in the VMDP source in October. Yet the VMDP container image that SUSE Virtualization
attaches to Windows VMs today (`registry.suse.com/suse/vmdp/vmdp:2.5.5`, built in July 2025)
still has the old `pvvxscsi` 1.0.1.14 with bus type 1. Release 2.5.6 ships `pvvxscsi`
1.0.1.20 with bus type SAS (`0xA`), so clustering works with the stock driver.

## A new test suite for VMDP

Until now there was no automated way to check a VMDP build. I wrote one
([SUSE/vmdp#19](https://github.com/SUSE/vmdp/pull/19), in review): PowerShell scripts
that run inside a Windows guest, plus two host-side runners, one for plain QEMU/KVM and one
for any KubeVirt cluster such as SUSE Virtualization. Every check prints one line,
`RESULT <name> PASS|FAIL|SKIP`, so a run ends with a simple count. Driver Verifier, the
Windows tool that checks drivers for mistakes, stays on for the whole run.

![Checklist of the VMDP driver test suite. Checks inside Windows, per run: disk identity 12, safe answer sizes 25, size and sector layout 5, thin provisioning 10, write cache 1, trim 1, failed write-through write 1, data integrity 1, bus reset 1, full request queue 6. Crash and disruption tests: power loss 4 runs, hard reset 2, pause 1, backup freeze 3, disk resize 2, live migration 4, whole 2.5.6 package 1. Result: 254 checks passed, 0 driver failures, 0 of 139,879 confirmed writes lost](test-suite-checklist.svg)

What each group checks, in plain words:

### Checks inside the guest

- **Disk identity:** every disk reports its serial number and a unique identifier, so
  Windows never mistakes one disk for another.
- **Safe answer sizes:** when Windows asks for a short answer, the driver never returns
  more bytes than requested.
- **Size and sector layout:** the reported size, sector size and alignment are correct,
  including for 4K-sector disks.
- **Thin provisioning:** the disk reports that it can free unused space, and refuses the
  command it does not support.
- **Write cache:** Windows can turn the write cache off and on, and the setting stays.
- **Trim:** "Optimize Drives" (ReTrim) frees unused space without errors.
- **Failed write-through writes:** a write that must reach the disk goes to a disk set up
  to fail, and the driver must report the failure.
- **Data integrity:** four 1 GiB files are copied under heavy load and compared bit for bit.
- **Bus reset:** Windows resets the bus 10 times while the disk is busy. Every request must
  finish exactly once and the disk must keep working.
- **Full queue:** many parallel reads, writes, cache flushes and trims run until the
  request queue is completely full; nothing may fail.

### Crash and disruption tests

In each of these, a background writer saves numbered 1 MiB blocks and records each block
only after Windows confirms it is saved. After the event, every confirmed block is read
back and checked, `chkdsk` must be clean, and the Windows event log must show no disk
errors and no crashes.

- **Power loss:** the VM's QEMU process is killed instantly, like pulling the power cable.
- **Hard reset:** the VM is reset without a shutdown.
- **Pause and resume:** the VM is frozen for 30 seconds and then continued.
- **Backup freeze:** Windows is asked to freeze disk writes for a backup (VSS), as backup
  tools do, and the host checks that no write reaches the disk while it is frozen and that
  writes start again afterwards.
- **Disk resize:** a disk grows while idle and three times under load; Windows must see
  each new size.
- **Live migration:** the VM moves between two hosts while writing.

### Results for the 2.5.6 build

| Test | Result |
|---|---|
| Guest checks, KubeVirt (virtio-blk) | 56 passed, 0 failed |
| Guest checks, QEMU/KVM, including the failed-write test | all passed |
| All three 2.5.6 drivers together (boot disk on `pvvxscsi`, network on `pvvxnet`) | 56 passed, then a power loss with 28,714 confirmed writes, none lost |
| Bus resets | 200 resets in 20 runs, all passed |
| Power loss, hard reset, pause, backup freeze | 0 confirmed writes lost in any run |
| Full queue | 346,935 I/Os, 13,797 flushes, 26 trims, 0 failures |
| Disk resize | passed; the driver saw the change within 8 ms |
| Live migration | 4 of 4 moves, 26,956 confirmed writes, none lost |

I tested lab-signed builds of the release code. After the release, I compared them with the
drivers in the published `VMDP-WIN-2.5.6-Community.iso`: with the signature removed, all nine
`pvvxblk`, `pvvxscsi` and `pvvxnet` files for Server 2016, 2019/Windows 10 and 2022/2025/Windows 11
are byte-for-byte identical to the ones tested.

## Performance: 2.5.5 vs 2.5.6

I compared the drivers SUSE Virtualization attaches to Windows VMs today (VMDP 2.5.5 from
`registry.suse.com/suse/vmdp/vmdp:2.5.5`) with 2.5.6, on two identical VMs.

| | Setup |
|---|---|
| Host | One Dell PowerEdge R640, SUSE Virtualization v1.10.0-rc4 (KubeVirt 1.9.1) |
| Storage | Local LVM thin volume on a PERC H740P RAID set of SATA SSDs |
| VMs | Two clones of the same Windows Server 2025 image, 8 vCPUs, 32 GiB RAM; one runs 2.5.5, the other 2.5.6 |
| Disk under test | 32 GiB virtio-blk data disk (`pvvxblk`), fully written once before the first run |
| Tool | Microsoft DiskSpd, 15 s per test after a 3 s warm-up, unbuffered, write-through |
| Runs | Two runs per setting, one VM at a time; the charts show the average |

I ran each test with three disk settings that the SUSE Virtualization VM editor offers
(see [the earlier benchmark of these settings](/posts/vm-storage-performance-settings-benchmark-suse-virtualization/)):
**Default**; **Multi-queue**, which gives the disk one queue per vCPU (`blockMultiQueue`);
and **Multi-queue + 4 I/O threads**, which also spreads those queues over a pool of four host
threads (`ioThreadsPolicy: supplementalPool`).

![Bar chart of 4K random reads at queue depth 32 times 4 threads: VMDP 2.5.6 is faster than 2.5.5 with every setting](randread-qd32x4.svg)

![Bar chart of 4K write-through random writes at queue depth 32 times 4 threads: VMDP 2.5.6 is faster than 2.5.5 with every setting](randwrite-qd32x4.svg)

![Bar chart of 4K write latency at queue depth 1: VMDP 2.5.5 and 2.5.6 are about the same](randwrite-qd1.svg)

What the numbers mean:

- **Many requests at once, the common case for databases and file servers:** 2.5.5 lets
  Windows keep only a small number of requests in flight per disk, so the virtual disk sits
  partly idle. 2.5.6 reports the real queue size, and Windows fills it.
- **One request at a time:** the latency of a single request does not change, because the
  queue size does not matter when only one request is in flight.

- **Four I/O threads make the biggest difference for reads.** With 2.5.5, Windows cannot
  send enough requests to keep four host threads busy, so reads only reach 111k IOPS. With
  2.5.6 they reach 249k IOPS, more than double.

> [!WARNING] Write-through writes with I/O threads on this storage
> With multi-queue + 4 I/O threads, write-through writes drop to about 18k-19k IOPS with
> **both** drivers (2.5.5: 19.4k, 2.5.6: 18.2k). I saw the same drop in December with the
> upstream virtio-win driver on this RAID controller, and not on NVMe storage, so it comes
> from the host storage path, not from VMDP. If your Windows workload does many
> write-through writes (for example SQL Server transaction logs) on similar storage,
> benchmark the I/O thread setting before you use it.


## Results on every Windows version

> [!IMPORTANT] Update, 2026-12-18
> I have now tested the published 2.5.6 drivers on all six Windows versions they support.

I built cloud-init-ready images for Windows Server 2016 and 2019 and for Windows 10 and 11,
and reused existing images for Server 2022 and 2025. Each version got its own VM, all on the
same SUSE Virtualization host and running at the same time. Each VM started with the drivers
its image already had, and then:

1. installed the three 2.5.6 drivers from the published Community ISO, from the folder for
   that Windows version, and restarted;
2. checked that the new driver versions were loaded and that no device reported a problem;
3. ran the checks inside Windows: disk identity, safe answer sizes, size and sector layout,
   thin provisioning, write cache, trim, data integrity and bus reset;
4. ran a power loss, a hard reset, a pause and two backup freezes, each followed by the
   confirmed-writes check, `chkdsk`, the event log check and a crash check.

| Windows version | VM firmware | Drivers before the upgrade | Checks | Confirmed writes checked |
|---|---|---|---|---|
| Server 2016 | BIOS | VMDP 2.5.5 | 50 passed, 0 failed | 11,356, none lost |
| Server 2019 | UEFI with Secure Boot | VMDP 2.5.5 | 50 passed, 0 failed | 28,424, none lost |
| Server 2022 | BIOS | virtio-win (upstream) | 50 passed, 0 failed | 68,381, none lost |
| Server 2025 | BIOS | VMDP 2.5.5 | 50 passed, 0 failed | 26,592, none lost |
| Windows 10 22H2 | BIOS | VMDP 2.5.5 | 50 passed, 0 failed | 10,879, none lost |
| Windows 11 24H2 | UEFI with Secure Boot and TPM | VMDP 2.5.5 | 50 passed, 0 failed | 27,444, none lost |

Every version skipped one check: the failed write-through write test needs a disk that fails
on purpose, and only the QEMU/KVM runner can create one. Driver Verifier was off for these
runs.

What these runs showed:

- **2.5.6 fixes real problems on Server 2016.** Before the upgrade, the VMDP 2.5.5 drivers
  for Server 2016 failed 18 of the 22 disk identity and answer-size checks. Both test disks
  reported the same identifier, and Windows logged event 158, "Disk 2 has the same disk
  identifiers as one or more disks connected to the system". With 2.5.6, all 22 checks pass.
- **Server 2016 needs two extra steps with the Community ISO.** In the Community package,
  the Server 2016 drivers carry only SUSE's signature, not a Microsoft one, as the ISO's
  README says. `pnputil` refused them on a fresh Server 2016 until I turned on test-signing
  mode (`bcdedit /set testsigning on`, then a restart) and added SUSE's signing certificate
  to the machine's Trusted Publishers certificate store. On Windows 10, 11 and Server
  2019 to 2025 the Community drivers are also signed by Microsoft and install directly.
- **Server 2022 needed a guest agent for the backup freeze.** Its image had the upstream
  virtio-win drivers and no QEMU guest agent, the Windows service that the backup freeze
  goes through. After I installed the agent from the VMDP 2.5.6 ISO, both freezes passed
  (no writes while frozen, 35,989 confirmed writes checked afterwards).
- **On Server 2016 and 2019 the bus reset test does not reset anything.** On these two
  versions, every reset request the test sends comes back as "invalid function", so the
  test only shows that the disk keeps working under load. On Windows 10, 11 and Server 2022
  and 2025, all 10 resets were accepted. For Server 2019 the refusal comes from Windows:
  Windows 10 accepts the resets with the identical driver file. Server 2016 has its own
  driver build, so its case is still open.
- **Older Windows versions needed three small test suite fixes, and no driver fixes.** The
  OpenSSH server on Server 2019 drops double quotes from remote commands, DiskSpd 2.3 does
  not start on Server 2016 (version 2.2 does), and Windows PowerShell on Server 2016 did not
  see a drive letter the test had just created.

## What's next

More benchmark data: the comparison above is on Server 2025. I will add 2.5.5 vs 2.5.6
numbers for the other Windows versions to this post.

## Thanks

Thanks to Julien Niedergang for reviewing every pull request quickly, for the bus reset,
`/CETCOMPAT` and network fixes, and for building and signing the release.
