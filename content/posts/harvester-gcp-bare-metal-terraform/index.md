---
title: "SUSE Virtualization on Google Cloud bare metal, built with Terraform"
date: 2026-12-02
draft: false
tags: ["harvester", "suse-virtualization", "gcp", "google-cloud", "terraform", "bare-metal", "kexec", "longhorn", "netapp", "trident", "hyperdisk", "kube-ovn", "kubevirt", "live-migration", "storage", "fio", "cloud", "suse", "virtualization", "kubernetes"]
summary: "Two Terraform stages turn Google Cloud c3 bare-metal instances into a SUSE Virtualization (Harvester) cluster with no manual steps on the nodes, then add Longhorn, Google Cloud NetApp Volumes through Trident, an optional Hyperdisk CSI path and two dozen VMs. Live migration verified inside the guest on every storage option, including across regions."
images: ["og.jpg"]
---

![Infographic: SUSE Virtualization on GCP, built with Terraform. Stage 1, Terraform probes and holds metal capacity on Google Cloud c3-highcpu-192-metal, each node boots SUSE, checks itself and kexecs into the unattended installer, ending at SUSE Virtualization v1.10.0-rc4. Stage 2 configures Longhorn data disks, a Kube-OVN overlay at jumbo MTU, cloud images, NetApp Trident and 24 VMs. Three storage options with live migration results, and a warning to match Hyperdisks by WWN. Harvey the mascot in his miner's hard hat and safety gear holds a Terraform clipboard next to the SUSE chameleon.](hero.jpg)

**TL;DR**

- **`terraform apply` → two Ready SUSE Virtualization (Harvester) v1.10.0-rc4 nodes in about 36 minutes** on Google
  Cloud `c3-highcpu-192-metal`, with nothing typed on the nodes. Each node starts as an openSUSE Leap instance, checks itself and `kexec`s
  into the unattended Harvester installer from its startup script. Code:
  [github.com/abonillabeeche/harvester-gcp-terraform](https://github.com/abonillabeeche/harvester-gcp-terraform).
- **A second stage configures Harvester itself:** Longhorn data disks, a Kube-OVN overlay at jumbo MTU, cloud images,
  NetApp Trident with a Google Cloud NetApp Volumes StorageClass, and 24 VMs.
- **Live migration works on all three storage options, checked inside the guest** (same boot ID, uptime keeps
  counting): Longhorn and NetApp Volumes even **across regions** (europe-west1 ↔ europe-west4, about 10 s, 1% ping
  loss), Hyperdisk multi-writer within one zone (4 s).
- **Metal capacity is the hard part, not the install.** There's no capacity API; a small script probes zones with a
  reservation and holds what it finds in seconds.
- **Biggest trap:** on GCE metal every Hyperdisk is a namespace of one NVMe controller, numbered by attach order.
  Matching disks by name or glob formatted the wrong disks during testing; matching by WWN fixed it.

> [!IMPORTANT] Update, 2026-12-03
> I rebuilt the cluster from a fresh clone of the repo with the openSUSE Leap bootstrap: `kexec` to three Ready
> nodes in 25 minutes, stage 2 (98 resources) in one apply, and in-guest live migration again on all three storage
> options (Longhorn 11 s and NetApp Volumes 8 s across regions, Hyperdisk 4 s within a zone, 1% ping loss each).
> openSUSE needed two script fixes, both in the repo: its btrfs root makes `findmnt` report subvolumes (use
> `findmnt -v`), and its guest agent logs startup scripts only to the journal, so the script now copies its output
> to the serial console. `terraform destroy` of both stages removed everything.

In November I installed Harvester on Google Cloud bare metal by hand, using the same Ubuntu → `kexec` trick that
works on [Vultr](/posts/suse-virtualization-vultr-bare-metal-ai-factory-a16/) and that
[AWS](/posts/harvester-aws-ec2-longhorn-v2-fsx-ontap/) forces on you for different reasons. It worked, but it took an
evening of SSH sessions and notes. This time the goal was a repeatable build: Terraform does the bulk of the work, and
every lesson from the manual run becomes a check in code, not a step someone has to remember.

![Harvester dashboard: version v1.10.0-rc4, 3 hosts, 26 virtual machines, 5 images, 26 volumes, 570 CPU cores and 1.47 TiB memory](dashboard.jpg)

## Why `kexec`

Harvester's installer needs UEFI firmware, and GCE gives you no way to boot your own ISO or iPXE image on bare metal.
What GCE does give you is its own images, and on C3 metal those boot **UEFI** with `kexec` allowed. So every node
starts from Google's openSUSE Leap image (UEFI, the IDPF network driver C3 metal needs, no premium license), downloads the Harvester kernel and initrd from a small boot server on the
private network, and jumps straight into the installer with an unattended configuration. Harvester's installer writes a
normal UEFI install to the boot disk, and from then on the node boots Harvester by itself.

My manual build used Ubuntu for this step; the Terraform uses openSUSE Leap. One detail decides which image you
pick: GCE keeps an image's license attached to the boot disk after Harvester has overwritten it. My boot disks still
carried the `ubuntu-2404-lts` license tag after the install, and a premium image such as on-demand SLES would keep
billing for SLES for as long as each node exists. Google's openSUSE Leap image carries no premium license.

## Stage 1: Google Cloud, and nodes that install themselves

Stage 1 (`infra/`) creates the Virtual Private Cloud (VPC) network, firewall rules, the boot server, the metal nodes
and their data disks. Nothing in it needs SSH. Most of the design comes from things that went wrong by hand:

| Lesson from the manual build | What the Terraform does |
|---|---|
| GCE only applies a VPC MTU change when an instance **starts**; reboot and reset don't, and stopping metal can lose the host | creates the network at MTU 8896, writes the same value into Harvester's install config, and nodes refuse to install if their fabric MTU differs |
| GCE builds the MAC address from the IP (`42:01` + the IPv4 in hex) | pins node IPs, so Terraform renders each node's config, including `hwAddr`, before the node exists |
| The cluster VIP needs an address GCE routes | VIP is a GCE alias IP on the first node |
| Joining nodes must reach the cluster through the VIP | join configs point at the VIP; nodes 2+ wait for it to answer before they install |
| A wrong NIC name or install disk means a broken node | each node computes both and aborts with a message on the serial console before touching the disk |

My first apply built two nodes. Timings from that run: Terraform finished in 1.5 minutes, the metal instances
booted their bootstrap OS 3 minutes later, the boot server finished downloading and verifying the release 6 minutes after
that, node 1's UI answered 14 minutes after its `kexec`, and node 2 was Ready 13 minutes after the VIP came up.

A third C3 metal node doesn't fit in one region: the default `C3_CPUS` quota is 500 vCPUs, which is two 192-vCPU
nodes. So the third node went to europe-west4. The VPC is global, so it joins the same cluster over the private
network; adding it was one entry in `nodes`, one in `subnets`, and an apply:

![Terminal output of find-capacity.sh reserving one c3-highcpu-192-metal in europe-west4-b, then terraform apply adding the subnet, the third metal node and a 500 GB Hyperdisk data disk per node: 8 added, 4 changed, 0 destroyed, followed by the node outputs with internal IPs, MACs and zones](stage1-apply.svg)

### Finding metal that exists

Metal capacity is scarce. In November every US zone I tried was out of C3 metal. GCE has no API that says where
capacity is; you find out when a create call fails with `ZONE_RESOURCE_POOL_EXHAUSTED_WITH_DETAILS`. My repo's
`find-capacity.sh` asks the same question with a **specific reservation** instead of a VM: it checks quota, tries
each zone in order, answers in seconds without booting anything, and holds the capacity. Terraform's instances
consume the reservation automatically, and you release it after the apply. Both reservations in this build (two
nodes in europe-west1-b, one in europe-west4-b) succeeded on the first zone tried.

### Post-install

`scripts/post-install.sh` waits for the UI, fetches a kubeconfig, sets the admin password through the API, pins
Harvester's `server-url` to the VIP (joins break on anything else), removes the published install configs, which
contain the cluster token, and enables the Kube-OVN add-on.

![Harvester Hosts page: three Active, Healthy hosts with 190 CPU cores and 503 GiB memory each, internal IPs on two subnets](hosts.jpg)

## Stage 2: everything inside Harvester

Stage 2 (`harvester/`) talks to the new cluster with the Harvester, Kubernetes, kubectl and Helm providers. It reads
stage 1's state, so both stages always agree on MTU, keys and disks:

![Terminal output of terraform apply for stage 2: Harvester csi-driver-config setting, PD CSI driver namespace, secret, Deployment and DaemonSet, two Hyperdisk StorageClasses, the NetApp StorageClass, Trident Helm release and backend, snapshot classes and VMs; 58 resources added](stage2-apply.svg)

- **Networking:** C3 metal has one virtual NIC and GCE drops traffic from MAC addresses it didn't assign, so VM
  networks are Kube-OVN overlays. Jumbo frames run end to end: NIC and management bridge at 8896, Kube-OVN at 8846,
  the VM subnet at 8796. VM-to-VM throughput across nodes went from 10.3 Gbit/s at MTU 1400 in November to
  15.5–16.8 Gbit/s at 8796, between two 2 vCPU VMs.
- **Images and VMs:** Ubuntu 24.04, openSUSE Leap 15.6 and Debian 13 cloud images, and 24 VMs spread over the
  nodes. The VMs are plain KubeVirt manifests applied by Terraform, because the Harvester provider (v1.9.1) can't read
  back VMs whose overlay NIC Harvester v1.10 switches to the `managedTap` binding.

> [!NOTE] Release-candidate workaround
> In v1.10.0-rc4, Kube-OVN v1.17 runs as a secondary CNI and doesn't program the outbound NAT that `natOutgoing`
> asks for, so overlay VMs can't reach the internet
> ([harvester#12512](https://github.com/harvester/harvester/issues/12512)). Stage 2 deploys a tiny DaemonSet that
> keeps one MASQUERADE rule for the overlay subnet on every node. It's a single variable to turn off once a fixed
> release ships.

## Three ways to store VM disks

Running VMs on Harvester in a cloud only pays off if live migration keeps working. KubeVirt needs a ReadWriteMany (RWX)
volume for that, so every option below was judged on one question first: does a running VM survive a migration?

![Harvester Storage Classes page: gcnv-flex (csi.trident.netapp.io), hyperdisk-rwx-europe-west1-b and hyperdisk-rwx-europe-west4-b (pd.csi.storage.gke.io), and the Longhorn classes](storageclasses.jpg)

### Longhorn on Hyperdisk

Longhorn, Harvester's built-in storage, uses the rest of each 1 TB boot disk plus a 500 GB Hyperdisk Balanced data
disk per node. Stage 1 attaches the data disks to running instances, so adding one never recreates a node.

Getting those disks into Longhorn is where the biggest trap was. On GCE metal **every Hyperdisk is a namespace of the
same NVMe controller** (`nvme0n1`, `nvme0n2`, …), the numbering follows attach order, and every namespace reports the
same serial, `nvme_card-pd`. On the third node, which had its data disk attached at creation, the bootstrap OS saw the boot
disk as `nvme0n2`. Its pre-flight check caught it before installing to the wrong disk, and nodes now pin the
install target by PCI path.

Harvester's automatic disk provisioning made it worse. With `/dev/nvme*` as the provisioning pattern, Harvester also
grabbed and formatted every volume a CSI driver attached later, which at first looked like the CSI driver losing
data. What fixed it is the one stable identity a namespace has: its EUI, which GCE derives from the disk ID
(`eui.` + the disk ID in hex + 16 zeros). Stage 1 outputs the WWN of each data disk, and stage 2 provisions exactly
those block devices.

### Google Cloud NetApp Volumes through Trident

NetApp Volumes is Google's managed NetApp service, and Trident is NetApp's supported CSI driver for it. Stage 1
creates a Private Service Access peering, a storage pool and a service account; stage 2 installs Trident 26.10.2 with
Helm and adds a `gcnv-flex` StorageClass. VM disks are RWX Filesystem volumes over NFS, which KubeVirt migrates
without any shared block storage.

Two things changed since the docs I started from:

- **Flex File is retired.** Since 2026-09-15 new Flex pools must be **Flex Unified**, which serves NFS as well as
  iSCSI and NVMe/TCP block. A zonal Flex pool also takes the zone itself as its location.
- **Harvester v1.10 checks third-party StorageClasses.** It rejects a class for another provisioner unless it carries
  `cdi.harvesterhci.io/storageProfileVolumeModeAccessModes`, here `{"Filesystem":["ReadWriteMany"]}`. Harvester then
  keeps the CDI storage profile in sync, so images imported straight onto NetApp Volumes and VM disks cloned from
  them come out migratable.

Because the pool is reachable from anywhere in the global VPC, a VM can move between regions:

![Terminal output: nfs-vm2 on a NetApp Volumes RWX Filesystem disk, boot ID 9fdbc3ef before and after live migration from europe-west4-b back to europe-west1-b; migration took 10 seconds and 3 of 300 pings at 100 ms were lost](migrate-netapp.svg)

### Hyperdisk multi-writer through the PD CSI driver

> [!WARNING] Not supported by Google
> Google supports the Compute Engine Persistent Disk (PD) CSI driver only as part of GKE. My repo ships it as an
> opt-in (`pd_csi = true`) for testing; don't build production on it.

GCP allows multi-writer Hyperdisk on bare metal only for Hyperdisk Balanced on C3, which is exactly this shape, and
that's what makes RWX block volumes and live migration possible. Upstream's v1.29.1 manifests needed four changes on
Harvester: the release overlay points at a private image, the node plugin skips control-plane nodes (all three
Harvester nodes are control-plane nodes), a metrics port collides with flanneld on 8081, and the Windows DaemonSet
isn't needed. With those, and with disks provisioned by WWN, a VM migrates between nodes in the same zone:

![Terminal output: hd-vm on a Hyperdisk RWX Block disk, boot ID 2af15590 before and after live migration in europe-west1-b; migration took 4 seconds and 7 of 300 pings at 100 ms were lost](migrate-hyperdisk.svg)

Zonal disks only attach to instances in their own zone, so the StorageClass is created per zone and VMs get a zone
affinity. A migration to the europe-west4 node was correctly refused at scheduling.

### Numbers

Same fio run in each case: a 4 vCPU / 8 GiB Ubuntu VM, direct I/O on a 4 GiB file, 30 seconds per test.

| | Longhorn on Hyperdisk (3 replicas) | NetApp Volumes, Flex Unified 1 TiB | Hyperdisk Balanced 20 GiB (PD CSI) |
|---|---|---|---|
| 4k random read / write IOPS, QD32 | 5,625 / 2,218 | 1,022 / 1,022 | 3,000 / 3,000 |
| 1M sequential read / write, QD8 | 686 / 437 MB/s | 64 / 64 MB/s | 140 / 140 MB/s |
| Live migration | any node, also across regions | any node, also across regions | same zone only |

NetApp and Hyperdisk land exactly on their provisioned performance: a 1 TiB Flex Unified pool starts at 1,024 IOPS
and 64 MiB/s, and a 20 GiB Hyperdisk Balanced volume at 3,000 IOPS and 140 MiB/s. Read those columns as baselines
you pay to raise, not as limits of the design. Longhorn writes three replicas, one of them in another region, which
shows in its write numbers.

## Takeaways

- **Bare metal on Google Cloud runs Harvester well, and Terraform can own the whole build.** What's left by hand is
  running `find-capacity.sh` and `post-install.sh`, and both are scripts.
- **Plan VM storage around live migration.** On this cluster that means Longhorn or NetApp Volumes; both migrate
  across regions. Hyperdisk through the PD CSI driver works but stays inside a zone and isn't supported by Google.
- **Never identify GCE metal disks by name.** Use PCI paths for the install target and WWNs for data disks.
- **Set the MTU when you create the network.** Changing it later means stopping metal instances you may not get back.

On replication and disaster recovery: NetApp Volumes replicates Flex Unified volumes in-region, cross-region and
cross-project, and a Flex Unified pool in ONTAP mode exposes the ONTAP APIs that SnapMirror-based tooling expects.
That's the next thing I want to test on this setup.
