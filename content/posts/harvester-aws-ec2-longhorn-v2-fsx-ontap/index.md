---
title: "SUSE Virtualization on AWS: nested EC2, Kube-OVN, and four storage classes benchmarked"
date: 2026-11-19
draft: false
tags: ["harvester", "suse-virtualization", "aws", "longhorn", "netapp", "kube-ovn", "kubevirt", "benchmark", "ec2", "fsx", "ontap", "trident", "iscsi", "nvme-of", "spdk", "cloud", "live-migration", "storage", "postgresql", "windows", "fio", "suse", "virtualization", "kubernetes"]
summary: "A 9-node SUSE Virtualization (Harvester) cluster across three AWS Availability Zones on nested-virtualization EC2 instances: networking with Kube-OVN, Longhorn v2 on local NVMe vs EBS gp3, FSx for NetApp ONTAP over iSCSI and NVMe/TCP, and EFS, benchmarked with fio and PostgreSQL inside VMs."
images: ["og.jpg"]
---

![Infographic: SUSE Virtualization on AWS. Left, a 9-node Harvester cluster on nested EC2 across three AZs, single ENA interface at MTU 9000 and a Kube-OVN overlay. Right, the four StorageClasses with headline results: Longhorn v2 on local NVMe 58,119 read / 22,244 write IOPS, FSx for NetApp ONTAP best PostgreSQL at about 5,600 TPS, EFS high latency, EBS gp3 capped. Harvey the mascot in his miner's hard hat and safety gear holds an AWS BENCH clipboard.](hero.jpg)

**TL;DR**

- SUSE Virtualization (Harvester) v1.10.0-rc2 runs on AWS as a **9-node cluster spread across three Availability Zones (AZs)**, on EC2 instances with nested virtualization. VM CPU, memory and disk IOPS match what I measured on Google Cloud bare metal.
- **Networking:** each node has one ENA network interface at MTU 9000. AWS drops traffic from MAC addresses it didn't assign, so VM networks are **Kube-OVN overlays**. Two settings in the install configuration make the network work.
- **Storage choice is the big win:** the same cluster can offer **Longhorn v2, FSx for NetApp ONTAP (iSCSI or NVMe/TCP), EBS gp3 and EFS** as StorageClasses, each with different cost, speed and protection.
- **Longhorn v2 belongs on local NVMe (instance store), not on EBS.** On gp3, 4k random writes stop at 5,998 IOPS. On the NVMe that comes with `m8id` instances, the same VM did **58,119 read / 22,244 write IOPS** and 1.7 GB/s sequential reads, with 3 replicas in 3 AZs.
- **FSx for NetApp ONTAP over iSCSI gave the best PostgreSQL result** (about 5,600 TPS at 2.8 ms), plus instant clones and snapshots, at about 1.75× Longhorn's storage cost per TiB. Gen2 NVMe/TCP costs more and did worse on PostgreSQL in my test. **EFS** works but has 8–9 ms sync-write latency.
- **Zone awareness pays off:** with topology labels set at install, etcd and the control plane spread one per AZ, Longhorn keeps one replica per AZ, and VMs live-migrate between AZs.

I wanted to know whether SUSE Virtualization is a credible way to run VMs on AWS: the
same product you run on-premises, with live migration, VM networks and real storage
choices. This post walks through the instance choice, the cluster layout, the
networking, four storage options and how they perform with VMs on top.

## Picking the instance type

Harvester's installer requires UEFI firmware. Every x86 bare-metal (`*.metal`) instance
on AWS boots in legacy BIOS mode, so x86 bare metal is ruled out. Since February 2026,
regular EC2 instances can run **nested virtualization**: you enable it at launch with
`--cpu-options NestedVirtualization=enabled`. Supported families include M8i, C8i, R8i
and the 7i families, including the models with local NVMe. These instances boot UEFI and expose
`/dev/kvm`, so Harvester runs KubeVirt VMs inside them.

I used `m8i.4xlarge` (16 vCPU, 64 GiB, Intel Granite Rapids, $0.85/h on demand) and,
for the final cluster, `m8id.4xlarge`: the same instance plus a 950 GB local NVMe disk
($1.04/h). Before building on nested virtualization I checked what it costs: same
2 vCPU / 4 GiB Ubuntu VM, same benchmark, against Google Cloud's bare-metal
`c3-highcpu-192-metal`.

| Inside a 2 vCPU VM | AWS `m8i.4xlarge` (nested) | GCP `c3-highcpu-192-metal` (bare metal) |
|---|---|---|
| CPU, sysbench 1 / 2 threads | 1,256 / 2,475 events/s | 1,247 / 2,470 events/s |
| Memory bandwidth | 38,918 MiB/s | 33,052 MiB/s |
| 4k random read / write, QD32 | 18,227 / 11,709 IOPS | 18,016 / 9,027 IOPS |
| Live migration interruption | 4 s, 2 pings lost (100 ms interval) | 4 s, 2 pings lost |

For a VM, the nested instance performs like bare metal; the guest even sees the `vmx`
CPU flag. Nesting doesn't change the network, which is covered below.

## Cluster layout: three AZs, zone-aware from the start

- **9 nodes, 3 per AZ** (us-east-2a, 2b, 2c), one subnet per AZ in one VPC. AZs in a
  region are connected with low latency, so a single Harvester cluster can span them.
- **Capacity varies by AZ.** `m8id.4xlarge` was sold out in us-east-2b that day, so
  that AZ runs `r8id.4xlarge`: same CPU, same 950 GB NVMe, more RAM (128 GiB). Both are
  8th-generation Intel, so VMs live-migrate between all nine nodes.
- **Set zone labels in the install configuration**, so they exist before a node joins:

  ```yaml
  os:
    labels:
      topology.kubernetes.io/region: us-east-2
      topology.kubernetes.io/zone: us-east-2b
  ```

  Harvester uses these labels when it promotes nodes to the control plane, and it put
  one etcd member in each AZ. On an earlier cluster where the labels came after the
  join, two of the three etcd members landed in the same AZ.
- **Cluster virtual IP (VIP):** add it as a secondary private IP on the first node's
  network interface (`aws ec2 assign-private-ip-addresses`). A VPC only delivers
  traffic to addresses it has assigned, so an ARP announcement alone isn't enough.
- **Install disk:** nodes with local NVMe have two NVMe devices (EBS root and instance
  store), and their names can swap between boots. Point the installer at the EBS volume
  by ID, `/dev/disk/by-id/nvme-Amazon_Elastic_Block_Store_vol<volume-id>`, so the
  operating system never lands on the ephemeral disk.
- **IAM:** an instance profile with `AmazonEBSCSIDriverPolicy` and
  `AmazonEFSCSIDriverPolicy` lets the AWS CSI drivers create volumes. Security groups
  allow SSH, HTTPS and the Kubernetes API only from my address, and all traffic inside
  the VPC.

## What zone and topology awareness buys you

Spreading nodes across AZs only helps if every layer knows where each node is. The
standard Kubernetes labels `topology.kubernetes.io/region` and
`topology.kubernetes.io/zone`, set at install time, give each layer that information:

- **Control plane and etcd:** Harvester promotes three nodes to the control plane and
  picks one per zone. etcd keeps quorum with two of three members, so the cluster API
  stays up if a whole AZ goes down.
- **Longhorn replicas:** with `replica-zone-soft-anti-affinity` set to `false`, each of a
  volume's three replicas lives in a different AZ. Losing an AZ costs one replica, and
  the VM disk stays available.
- **VM placement:** VMs can use `topologySpreadConstraints` on
  `topology.kubernetes.io/zone`, so a group of VMs (web servers, database replicas)
  lands across AZs instead of on one node or zone.
- **Zone-aware storage:** EBS volumes are zonal, and the EBS CSI driver creates each one
  in the zone where its VM first runs (`WaitForFirstConsumer`). FSxN Multi-AZ keeps a
  standby file server in a second AZ.
- **Live migration across AZs** works (tested below), so you can drain an AZ for
  maintenance without shutting VMs down.

There's a cost. Synchronous replication across AZs adds latency to every write
(visible in the Longhorn benchmarks below), and AWS charges $0.01/GB in each direction
for traffic between AZs. I didn't simulate an AZ failure; the points above describe how
each layer is designed to behave.

## Networking: jumbo frames underneath, Kube-OVN overlays for VMs

Each node has one ENA network interface. Two settings in Harvester's management
interface configuration matter on EC2:

```yaml
install:
  management_interface:
    interfaces:
      - hwAddr: "<node-mac>"
    method: dhcp
    bond_options:
      mode: active-backup
      miimon: "100"
      fail_over_mac: active   # without it, ENA refuses the bond's MAC change
    mtu: 9000                 # without it, the bridge and the bond end up at different MTUs
```

- **`fail_over_mac: active`:** Harvester always builds a bond under its management
  bridge, and a bond normally rewrites the NIC's MAC address. ENA rejects that
  (`Error -95 calling set_mac_address`) and the node has no network.
- **`mtu: 9000`:** ENA defaults to 9001, and Harvester accepts at most 9000. If you
  leave it unset, nodes join and then hang on TLS-sized packets.

With both set, the path MTU between nodes is 9000, including across AZs (AWS allows
jumbo frames within a VPC).

**VM networks have to be overlays.** AWS drops frames from MAC addresses it didn't
assign, so bridged and VLAN VM networks can't work, on bare metal or nested. Kube-OVN
solves this: VM traffic is encapsulated in host-to-host traffic, which AWS accepts.
Enable the `kubeovn-operator` add-on in Harvester, then create a subnet and a network
attachment:

```yaml
apiVersion: kubeovn.io/v1
kind: Subnet
metadata: {name: vm-net}
spec:
  vpc: ovn-cluster
  protocol: IPv4
  cidrBlock: 172.20.10.0/24
  gateway: 172.20.10.1
  provider: vm-net.default.ovn
  natOutgoing: true            # VMs reach the internet through the node
  enableDHCP: true
  mtu: 1400
  dhcpV4Options: "lease_time=3600,router=172.20.10.1,server_id=169.254.0.254,server_mac=0a:58:a9:fe:00:fe,dns_server=169.254.169.253,mtu=1400"
---
apiVersion: k8s.cni.cncf.io/v1
kind: NetworkAttachmentDefinition
metadata: {name: vm-net, namespace: default, labels: {network.harvesterhci.io/type: OverlayNetwork}}
spec:
  config: '{"cniVersion":"0.3.1","name":"vm-net","type":"kube-ovn","server_socket":"/run/openvswitch/kube-ovn-daemon.sock","provider":"vm-net.default.ovn"}'
```

Two practical notes: put a **single** DNS server in `dhcpV4Options` (Kube-OVN splits the
option on commas), and create overlay subnets **after** all control-plane nodes are
promoted, or restart `kube-ovn-controller` if VMs report `not found logical switch`.

Measured between `m8i.4xlarge` nodes in one AZ:

| Path | Result |
|---|---|
| Host ↔ host, 1 / 8 streams | 4.96 / 14.9 Gbit/s (AWS limits a single flow to about 5 Gbit/s) |
| Host ↔ host latency, path MTU | 0.28 ms, 9000 |
| VM ↔ VM over the overlay (MTU 1400), 1 / 4 streams | 4.6 / 7.35 Gbit/s, 0.5 ms average |
| Live migration on the overlay | 4 s, 2 pings lost at 100 ms, IP address kept |

## StorageClasses: four options on one cluster

Harvester works with any CSI driver, so on AWS you can offer several kinds of VM storage
side by side and pick per VM:

| StorageClass | What it is | Live migration | Fast clones | Survives an AZ outage |
|---|---|---|---|---|
| `lhv2` | Longhorn v2 on local NVMe, 3 replicas (1 per AZ) | yes (RWX block) | full copy by default; linked-clone mode available | yes |
| `fsxn` | FSx for NetApp ONTAP via Trident (iSCSI or NVMe/TCP) | yes (RWX block) | yes (FlexClone) | yes with Multi-AZ |
| `ebs-gp3` | EBS gp3 via the AWS EBS CSI driver | no (single attach) | via EBS snapshots | no |
| `efs` | EFS via the AWS EFS CSI driver (NFS) | yes (RWX filesystem) | no | yes |

## Longhorn v2 on local NVMe

### Why not EBS

I started where most people would: a 1 TiB gp3 EBS volume per node (6,000 IOPS,
500 MiB/s) as a Longhorn v2 disk, with 2 replicas. It works, but it caps each volume.
Every write goes to two EBS volumes, so a volume can't write faster than one disk's IOPS
limit. EBS also already replicates each volume inside its AZ, so you pay for
redundancy twice.

Longhorn is designed for local disks, with its own replicas as the protection. On AWS
that means **instance store**: NVMe disks physically attached to the host. They come
with the instance at no extra charge beyond the instance price, they are fast, and they
are **erased when the instance stops or its host fails** (a reboot keeps them). Because
of that, I used 3 replicas, one per AZ.

### Which instances have local NVMe

Only instance types with a `d` in the name (`m8id`, `c8id`, `r8id`) and the
storage-optimized `i` families (`i7i`, `i7ie`) include instance store. Disk count and
size are fixed by the instance size. **You can't attach more instance-store
disks;** to get more, pick a larger size. All of these also support nested
virtualization:

| Instance | vCPU / RAM | Local NVMe |
|---|---|---|
| `m8id.4xlarge` | 16 / 64 GiB | 1 × 950 GB |
| `m8id.8xlarge` | 32 / 128 GiB | 1 × 1,900 GB |
| `m8id.24xlarge` | 96 / 384 GiB | 2 × 2,850 GB |
| `m8id.48xlarge` | 192 / 768 GiB | 3 × 3,800 GB |
| `c8id.4xlarge` / `r8id.4xlarge` | 16 / 32 GiB or 128 GiB | 1 × 950 GB |
| `i7i.4xlarge` | 16 / 128 GiB | 1 × 3,750 GB |
| `i7i.48xlarge` | 192 / 1,536 GiB | 12 × 3,750 GB |
| `i7ie.48xlarge` | 192 / 1,536 GiB | 16 × 7,500 GB |

An existing `m8i` instance can switch to `m8id` while stopped (`aws ec2
modify-instance-attribute --instance-type`, then re-enable nested virtualization with
`aws ec2 modify-instance-cpu-options --nested-virtualization enabled`). Launching the
right type from the start is simpler.

### Adding the disks to Longhorn

Harvester lists the NVMe disk as an unused block device. Enable the v2 data
engine, then hand each disk to Longhorn:

```console
# enable the Longhorn v2 data engine (reserves 2 GiB of hugepages per node)
$ kubectl patch settings.harvesterhci.io longhorn-v2-data-engine-enabled --type merge -p '{"value":"true"}'

# place each replica in a different AZ
$ kubectl -n longhorn-system patch settings.longhorn.io replica-zone-soft-anti-affinity --type merge -p '{"value":"false"}'

# run the SPDK engine on CPUs 12-15, away from CPU 0
$ kubectl -n longhorn-system patch settings.longhorn.io data-engine-cpu-mask --type merge -p '{"value":"{\"v2\":\"0xF000\"}"}'

# list block devices and find the instance-store disk on each node
$ kubectl -n longhorn-system get blockdevices.harvesterhci.io -o custom-columns=NAME:.metadata.name,NODE:.spec.nodeName,DEVICE:.status.deviceStatus.devPath,MODEL:.status.deviceStatus.details.model

# provision it as a Longhorn v2 disk with a tag the StorageClass can select
$ kubectl -n longhorn-system patch blockdevices.harvesterhci.io <name> --type merge -p \
  '{"spec":{"provision":true,"provisioner":{"longhorn":{"engineVersion":"LonghornV2","diskDriver":"aio"}},"tags":["lhv2"]}}'
```

In the Harvester UI the equivalent is **Hosts → (node) → Edit Config → Disks → Add
Disk**, with provisioner **Longhorn V2**. Look for the device model
"Amazon EC2 NVMe Instance Storage". Each node reported 881 GiB of usable v2 capacity.

```yaml
apiVersion: storage.k8s.io/v1
kind: StorageClass
metadata: {name: lhv2}
provisioner: driver.longhorn.io
allowVolumeExpansion: true
parameters: {dataEngine: v2, numberOfReplicas: "3", diskSelector: lhv2, migratable: "true", staleReplicaTimeout: "30"}
```

> [!WARNING] Load v2 VM images through CDI
> Harvester's default image backend creates a v1 volume even when the StorageClass says
> `dataEngine: v2`, and that volume can't be scheduled on v2 disks. Create the image with
> `backend: cdi` and `targetStorageClassName: lhv2`.

## FSx for NetApp ONTAP with Trident

FSx for NetApp ONTAP (FSxN) is a managed NetApp file system inside your VPC. With
NetApp Trident as the CSI driver you get:

- **RWX block volumes,** which KubeVirt needs for live migration;
- **FlexClone:** a VM disk cloned from an image is created instantly, with no data copied;
- **Multi-AZ** file systems that fail over to a standby in another AZ.

```yaml
apiVersion: trident.netapp.io/v1
kind: TridentBackendConfig
metadata: {name: fsxn, namespace: trident}
spec:
  version: 1
  storageDriverName: ontap-san
  sanType: nvme                 # use iscsi on first-generation file systems
  managementLIF: <svm-management-ip>
  credentials: {name: fsxn-vsadmin}
```

**Generation matters.** NVMe/TCP is only available on **second-generation** FSxN file
systems. First-generation file systems offer iSCSI only, and you can't change the
deployment type after creation. Node preparation differs by protocol:

- **iSCSI** needs `multipathd` enabled on every node, with a configuration that claims
  only NetApp LUNs (Harvester already runs `iscsid`). Push it with a Harvester CloudInit
  resource so it survives reboots.
- **NVMe/TCP** doesn't use `multipathd`: the kernel's native NVMe multipathing handles
  the paths to both FSxN nodes. Each node needs a unique NVMe host NQN, which Harvester
  nodes already have, and the `nvme_tcp` kernel module, which Longhorn v2 already loads.

| Multi-AZ, 2,048 GiB SSD | Gen1, iSCSI | Gen2, NVMe/TCP |
|---|---|---|
| Throughput tested | 1,024 MB/s | 768 MB/s |
| Throughput price | $1.20 per MB/s-month | $2.50 per MB/s-month |
| SSD price | $0.25 per GB-month | $0.25 per GB-month |
| Cost of the tested configuration | about $2.38/h | about $3.33/h |

## Benchmarks

**Method:**
- **VM:** Ubuntu 24.04, 4 vCPU / 8 GiB. Both the root disk and a raw 20 GiB data disk are
  on the storage under test.
- **Cluster:** otherwise idle, with the VM pinned to `m8i(d).4xlarge` nodes in one AZ.
- **fio:** direct I/O with libaio on the raw data disk, after writing 4 GiB first.
- **PostgreSQL 16:** pgbench with 16 clients, `fsync` and `synchronous_commit` on, data
  directory on the data disk.

I ran a **full** suite on four configurations and a **short** suite on three; each table
compares like with like.

**Full suite** (fio 30 s per test, pgbench scale 100, 3 × 120 s):

| Test | Longhorn v2 on gp3 (2 replicas, 1 AZ) | Longhorn v2 on local NVMe, 2 cores | Longhorn v2 on local NVMe, 4 cores | FSxN Gen1 iSCSI |
|---|---|---|---|---|
| 4k random read, QD32 | 11,974 IOPS, 2.66 ms | 41,821, 0.76 ms | 42,571, 0.75 ms | **59,275, 0.54 ms** |
| 4k random write, QD32 | 5,998, 5.32 ms | 21,581, 1.48 ms | 21,110, 1.51 ms | **28,003, 1.14 ms** |
| 1M sequential read, QD8 | 979 MiB/s | 1,262 MiB/s | **1,553 MiB/s** | 591 MiB/s |
| 1M sequential write, QD8 | 438 MiB/s | 246 MiB/s | 297 MiB/s | **587 MiB/s** |
| 4k write, QD1 | 694 IOPS, 1.42 ms | 801, 1.23 ms | 808, 1.22 ms | **932, 1.06 ms** |
| pgbench read-write TPS | 3,479–3,550 | 2,713–2,778 | 2,712–2,735 | **5,613–5,703** |
| pgbench average latency | 4.5 ms | 5.8 ms | 5.9 ms | **2.8 ms** |

**Short suite** (fio 15 s per test, pgbench scale 50, 60 s), same nodes:

| Test | Longhorn v2 on local NVMe, 4 cores | FSxN Gen2 NVMe/TCP | EFS (Elastic throughput) |
|---|---|---|---|
| 4k random read, QD32 | **58,119 IOPS, 0.55 ms** | 44,421, 0.72 ms | 11,116, 2.88 ms |
| 4k random write, QD32 | 22,244, 1.44 ms | **27,663, 1.16 ms** | 3,021, 10.6 ms |
| 1M sequential read / write | **1,693** / 319 MiB/s | 600 / **551** MiB/s | 490 / 239 MiB/s |
| 4k write, QD1 | 772 IOPS, 1.29 ms | **973, 1.03 ms** | 115, 8.67 ms |
| pgbench read-write TPS | **2,389 (6.7 ms)** | 984 (16.3 ms) | 727 (22.0 ms) |

**What the numbers say:**
- **Local NVMe removes Longhorn's EBS ceiling.** Random I/O went from 6k/12k IOPS to
  about 22k/42–58k, and sequential reads to 1.5–1.7 GB/s. Going from 2 to 4 SPDK cores
  only helped sequential throughput.
- **Longhorn writes pay for AZ protection.** Every write waits for the farthest of three
  replicas in three AZs, which is why sequential writes and pgbench are lower than in
  the single-AZ gp3 run.
- **FSxN Gen1 over iSCSI is the PostgreSQL winner.** ONTAP acknowledges writes from
  NVRAM, which helps small synchronous commits: about 2× Longhorn's TPS at half the
  latency.
- **FSxN Gen2 NVMe/TCP** matched Gen1 on raw fio, but PostgreSQL was much slower. In one
  run the VM also paused on a disk I/O error after the fio phase, with nothing wrong on
  the host or in ONTAP. Treat NVMe/TCP for VMs as something to validate first.
- **EFS** works for VM disks and supports live migration, but its 8.7 ms sync-write
  latency makes it a poor fit for databases.

### Boot time and live migration

**Boot time** is measured from starting an existing VM until a systemd unit in the guest
reports that the network is up, 5 runs each:

| | Longhorn v2 on gp3 | Longhorn v2 on local NVMe | FSxN Gen1 |
|---|---|---|---|
| Start → guest network up | 29–41 s (median 32) | 28–34 s (median 30) | **19–23 s (median 20)** |
| Guest's own boot time | about 10.6 s | about 10.3 s | about 9.4 s |

Guests boot in about 10 s everywhere. Longhorn's extra time comes before the
guest starts, while the v2 engine starts and connects its replicas.

**Live migration** (KubeVirt pre-copy) was measured with an in-guest heartbeat every
10 ms, which reports the longest pause the guest experiences:

| | Longhorn v2 on local NVMe | FSxN Gen1, same AZ | FSxN Gen1, across AZs |
|---|---|---|---|
| Idle: total time / longest guest pause | 2–3 s / 158–238 ms | 2–3 s / 203–288 ms | 13 s / 271–290 ms |
| During pgbench: total / pause | 10–13 s / 201–304 ms | 12–14 s / 283–486 ms | 17–20 s / 304–487 ms |
| pgbench TPS during the move | 2,636–2,706 | 5,528–5,557 | 4,215–4,555 |

All migrations succeeded. Moving a VM to another AZ works. Afterwards the VM in AZ c
talks to FSxN in AZ a, which costs about 20% of PostgreSQL throughput.

### Provisioning a Windows Server VM

A VM disk created from an image has to be cloned, and how the storage clones decides
how fast a new VM appears. My Windows Server 2025 image is large: 8.7 GiB on disk, but
a **36 GiB virtual disk**, because it wasn't shrunk after sysprep. That makes it a good
worst case.

- **FSxN:** FlexClone shares the image's blocks, so size doesn't matter. Windows VMs
  (2 vCPU / 4 GiB, 40 GiB disk) were ready, from create to Cloudbase-Init calling home,
  in **174–249 seconds** in a batch of ten, which is essentially the Windows boot.
- **Longhorn v2:** in its default `full-copy` mode, a clone copies the whole virtual
  disk and then builds the other replicas before the VM can start, so a large image
  takes noticeably longer.

To reduce the copy, Longhorn v2 offers a **linked-clone** mode (`cloneMode:
"linked-clone"` in the StorageClass, available in the Longhorn release that ships with
Harvester 1.10). Linked clones share the source volume's blocks copy-on-write instead of
copying them. I didn't test it here. Shrinking golden images helps in every mode: a
Windows image trimmed to a 12 GiB virtual disk has a third of the data to move.

## CSI details that matter on Harvester

- **Snapshots and backups:** the `csi-driver-config` setting needs an entry for each
  third-party driver (`csi.trident.netapp.io`, `ebs.csi.aws.com`), pointing to a
  VolumeSnapshotClass.
- **Images on third-party storage** use the CDI backend. For Trident, a CDI
  StorageProfile with `cloneStrategy: csi-clone` and RWX Block makes every VM disk a
  FlexClone. For EBS, use `cloneStrategy: snapshot`, because EBS has no CSI clones.
- **Online expansion:** the `csi-online-expand-validation` setting lists the drivers
  Harvester allows to grow a disk while the VM runs. Add `csi.trident.netapp.io`
  (Longhorn is there by default); without it Harvester refuses with `not online
  expandable with its provider`. With it, a NetApp disk grew from 1 GiB to 2 GiB and the
  guest saw the new size without a restart.
- **EBS gp3** (AWS EBS CSI driver, `WaitForFirstConsumer`) is zone-aware: a volume is
  created in the AZ where its VM first runs. An `m8i.4xlarge` can attach up to 32 EBS
  volumes (31 for VMs, plus the root disk). gp3 volumes attach to one instance at a
  time, so those VMs restart instead of live-migrating.
- **Don't put `encrypted: "true"` in an EBS StorageClass:** Harvester's webhook reads it
  as a request for Longhorn encryption and rejects it. Use account-level EBS encryption.


## Gotchas

- **x86 bare metal is BIOS-only on AWS.** Use nested-virtualization instances (or
  Graviton bare metal for arm64).
- **Install configuration:** set `fail_over_mac: active` and an explicit `mtu: 9000`,
  add zone labels, and point the install disk at the EBS volume by ID.
- **Deleting FSxN:** FlexClone parents (image volumes) can't be deleted while clones
  exist, and deleted volumes wait in ONTAP's recovery queue. If deletion fails with
  "has one or more clones", purge the queue from the ONTAP CLI
  (`set -privilege advanced; volume recovery-queue purge-all -vserver <svm>`).

## Cost

On demand, us-east-2:

| Item | $/h |
|---|---|
| 6 × `m8id.4xlarge` + 3 × `r8id.4xlarge` | 10.26 |
| 9 × 300 GiB gp3 root disks (6,000 IOPS / 250 MiB/s) | 0.54 |
| FSxN Multi-AZ Gen1, 2,048 GiB at 1,024 MB/s (optional) | 2.38 |
| FSxN Multi-AZ Gen2, 2,048 GiB at 768 MB/s (optional) | 3.33 |

Storage cost per usable TiB, using the configurations above:

| Option | Storage $/h | Usable | $ per usable TiB-hour |
|---|---|---|---|
| Longhorn v2 on gp3 (10 × 1 TiB, 2 replicas) | 1.53 | 5 TiB | 0.31 |
| Longhorn v2 on local NVMe (premium of `m8id`/`r8id` over `m8i`/`r8i`, 3 replicas) | about 1.78 | 2.6 TiB | 0.68 |
| FSxN Multi-AZ Gen1, iSCSI | 2.38 | 2 TiB | 1.19 |
| FSxN Multi-AZ Gen2, NVMe/TCP | 3.33 | 2 TiB | 1.67 |

## Takeaways

- **SUSE Virtualization on nested EC2 is a real option:** VM performance matches bare
  metal, live migration works within and across AZs, and Kube-OVN covers VM networking.
- **Best value: Longhorn v2 on instance-store NVMe.** It's AZ-resilient, has the best
  random-read and sequential-read numbers, and costs about 40% of FSxN Gen2 per TiB.
  Plan for 3 replicas, because the disks are ephemeral.
- **Best for databases and fast provisioning: FSxN over iSCSI.** It roughly doubles
  PostgreSQL throughput and makes clones instant, at about 1.75× the storage cost.
- **Offer more than one StorageClass.** Longhorn for general VMs, FSxN for databases and
  golden images, EBS gp3 for cheap single-AZ capacity, EFS for shared filesystem needs.
