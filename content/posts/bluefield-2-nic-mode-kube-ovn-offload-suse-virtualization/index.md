---
title: "From DPU to offload NIC: BlueField-2 and Kube-OVN hardware offload on SUSE Virtualization"
date: 2026-11-21
draft: true
tags: ["bluefield", "nvidia", "kube-ovn", "ovs", "sr-iov", "harvester", "suse-virtualization", "arm64", "networking"]
summary: "I switched three NVIDIA BlueField-2 cards on an ARM64 SUSE Virtualization cluster from DPU mode to NIC mode and connected them to Kube-OVN's hardware offload. Pods on the offloaded path reached 22.7 Gbit/s across nodes, against 5.1 Gbit/s on the default software path. Here is how, and the three things on SUSE Virtualization that got in the way."
images: ["og.jpg"]
---

**TL;DR**

- With hardware offload, pod-to-pod traffic between two nodes reached **22.7 Gbit/s** on a 25 GbE link. Over Kube-OVN's default software path, the same pods reached **5.1 Gbit/s**.
- Open vSwitch (OVS) reported the connection-tracking and VXLAN tunnel flows as `offloaded:yes, dp:tc`: the NIC processed them, not the host CPU.
- A BlueField-2 must run in **NIC mode** for this. In its default DPU mode, the card's own Arm processor controls the NIC's internal switch, so the host can't program it. Changing modes needs a cold power cycle.
- On SUSE Virtualization I had to work around three things: the PCI devices add-on deleted the virtual functions, Kube-OVN ignored the tunnel interface I set in the add-on, and the VM webhook rejects SR-IOV network interfaces.
- VMs are not working yet on this firmware. The VM receives its virtual function, but the function's firmware never finishes initializing.

## Background: the terms this post uses

**SR-IOV and virtual functions.** Single-root I/O virtualization (SR-IOV) lets one physical network port appear as several PCI devices. A real port is the *physical function* (PF). Each extra device is a *virtual function* (VF) that you can hand to a pod or a VM, which then talks to the hardware directly.

**eSwitch.** Every NVIDIA ConnectX and BlueField NIC contains an embedded switch, the eSwitch, that moves packets between the physical ports and the VFs. In `switchdev` mode, the Linux host programs the eSwitch: each VF gets a *representor*, a network interface on the host that stands in for the VF.

**Hardware offload.** OVS handles the first packet of each connection in software and then writes a TC flower rule (a Linux traffic-control filter) on the VF's representor. The NIC copies that rule into the eSwitch and handles the rest of the connection in hardware. NVIDIA calls this ASAP².

**DPU mode versus NIC mode.** A BlueField-2 is a data processing unit (DPU): a ConnectX-6 Dx NIC plus Arm cores running their own Linux. In DPU mode, which NVIDIA calls embedded CPU function (ECPF) mode, the Arm side controls the eSwitch. In NIC mode the host controls it, and the card behaves like a regular ConnectX-6 Dx.

Kube-OVN's [Mellanox offload guide](https://kube-ovn.readthedocs.io/zh-cn/stable/en/advance/offload-mellanox/) assumes the host controls the eSwitch. In DPU mode, asking the host for the eSwitch mode fails:

```console
$ devlink dev eswitch show pci/0001:01:00.0
kernel answers: Operation not supported
```

## Setup

| Item | Details |
|---|---|
| Cluster | 3 × Ampere Altra (ARM64) nodes, SUSE Virtualization v1.10.0-rc2, kernel 6.12 |
| NIC | NVIDIA BlueField-2, 2 × 25 GbE, firmware 24.49.1014 |
| Fabric | MikroTik CRS510 switch used only by the BlueField-2 ports, MTU 9000 |
| Kube-OVN | v1.16.4, installed by the `kubeovn-operator` add-on |
| SR-IOV device plugin | `sriov-network-device-plugin` v3.9.0 |

I report results for two nodes. A third card raises a firmware error (`synd 0x1`, `ext_synd 0x8b17`) every time it boots, so I left it out.

## Step 1: Switch the BlueField-2 to NIC mode

SUSE Virtualization nodes don't ship NVIDIA's tools, so I ran `mstflint` from a small privileged container. Its firmware settings showed DPU mode and no VFs:

```console
INTERNAL_CPU_MODEL                  EMBEDDED_CPU(1)
INTERNAL_CPU_ESWITCH_MANAGER        ECPF(0)
NUM_OF_VFS                          0
```

NVIDIA's NIC-mode settings, plus eight VFs per port:

```console
mstconfig -d 0001:01:00.0 -y s INTERNAL_CPU_PAGE_SUPPLIER=1 INTERNAL_CPU_ESWITCH_MANAGER=1 \
  INTERNAL_CPU_IB_VPORT0=1 INTERNAL_CPU_OFFLOAD_ENGINE=1 NUM_OF_VFS=8
```

![mstconfig after the change: page supplier, eSwitch manager and IB vport 0 owned by the host, 8 VFs](nic-mode-mstconfig.svg)

### Why it needs a power cycle

Firmware settings apply when the card resets. `mstfwreset` normally resets a NIC without rebooting the host, and it lists a supported level-3 reset:

![mstfwreset query: level 3 (driver restart and PCI reset) supported](mstfwreset-levels.svg)

In DPU mode the reset never completes. Each card waits for every host attached to it to agree, and the Arm side never answers:

```console
-I- Sending Reset Command To Fw             -Done
Waiting for mstfwreset to run on all other hosts, press 'ctrl+c' to abort
-E- fsm sync timed out.
```

A normal reboot doesn't reset the card either, because it stays powered from the PCIe slot. I shut each node down and powered it back on from its baseboard management controller (BMC). Afterwards the host controls the eSwitch:

![devlink: both ports in switchdev mode](devlink-switchdev.svg)

## Step 2: Create the VFs once per boot

Each port gets eight VFs. VFs 0–3 keep the `mlx5_core` network driver for pods. VFs 4–7 move to `vfio-pci`, the driver that passes a device through to a VM.

![VF driver split: VFs 0-3 on mlx5_core, VFs 4-7 on vfio-pci](vf-driver-split.svg)

> [!CAUTION] Create VFs only once per boot
> With firmware 24.49, VFs that are deleted and created again never finish initializing: the kernel logs "Waiting for FW pre-initializing (0x83020000)" and gives up after 120 seconds per VF. Whatever process changed the VF count then can't be stopped, and the node hangs on shutdown. Create the VFs once after boot, in this order: `legacy` mode with zero VFs, then `switchdev`, then the VFs.

A small loop in a DaemonSet does this. It writes a marker file in the host's `/run`, which is empty after every boot, so it never creates VFs twice.

### SUSE Virtualization's PCI devices add-on deleted the VFs

Harvester's `pcidevices-controller` creates one `SRIOVNetworkDevice` object for every SR-IOV-capable NIC it finds and enforces that object's VF count. In `switchdev` mode, each VF representor appears under the physical function's PCI address, and the controller treated the eight representors as eight more NICs:

```console
NAME            ADDR           NUMVFS
node-1-eth0     0001:01:00.0   0
node-1-eth1     0001:01:00.0   0
...
```

Each of those objects asked for zero VFs on the physical function, so the controller deleted the VFs, recreated them for the real object, and hit the firmware problem above. I disabled the add-on. Pods and VMs don't need it here, because they get their VFs from the SR-IOV device plugin.

## Step 3: Enable offload in Kube-OVN

The `kubeovn-operator` add-on exposes the setting. OVN load balancing must be off, because it relies on a hash action that the NIC can't offload:

```yaml
configurationSpec:
  components:
    hardwareOffload: true   # sets other_config:hw-offload=true in OVS
    enableLB: false
```

Kube-OVN on SUSE Virtualization tunnels traffic between nodes with **VXLAN**. By default, the tunnel endpoint is each node's management address. The `networking.interface` value in the add-on didn't reach Kube-OVN, so I set the tunnel interface per node instead:

```console
kubectl annotate node <node> ovn.kubernetes.io/tunnel_interface=enP1p1s0f0np0
```

After restarting `kube-ovn-cni`, the tunnel endpoints moved to the BlueField-2 ports on the fabric.

### SR-IOV device plugin and networks

My device plugin configuration offers two resources, both drawn from port 0, the port that carries the tunnel:

```json
{"resourceList": [
  {"resourcePrefix": "mellanox.com", "resourceName": "bf2_vf",
   "selectors": {"vendors": ["15b3"], "devices": ["101e"], "drivers": ["mlx5_core"], "rootDevices": ["0001:01:00.0"]}},
  {"resourcePrefix": "mellanox.com", "resourceName": "bf2_vf_vfio",
   "selectors": {"vendors": ["15b3"], "devices": ["101e"], "drivers": ["vfio-pci"], "rootDevices": ["0001:01:00.0"]}}
]}
```

Select the VFs by the physical function's PCI address (`rootDevices`). The `pfNames` selector found no VFs in `switchdev` mode.

Each resource gets a network attachment of type `kube-ovn` and a Kube-OVN subnet. Create the attachment first; SUSE Virtualization rejects a subnet whose attachment doesn't exist yet. For VMs, add `"vf_driver": "vfio-pci"` so that Kube-OVN plugs in only the representor and leaves the VF itself to the VM.

## Results

Two pods on different nodes, each with two extra interfaces: a VF on the offloaded path, and a veth pair on Kube-OVN's software path. Each test ran iperf3 with four streams for 20 seconds.

| Path | Throughput |
|---|---|
| VF, offloaded to the BlueField-2 | **22.7 Gbit/s** |
| veth, VXLAN over the management network (default) | 5.1 Gbit/s |
| veth, VXLAN over the BlueField-2 port in `switchdev` mode | 0.74 Gbit/s |

![iperf3 over the VF path: 22.7 Gbit/s](iperf-vf-path.svg)

OVS confirms the NIC handled the flows, including connection tracking (`ct`) and VXLAN encapsulation:

![OVS datapath flows marked offloaded:yes, dp:tc](ovs-offloaded-flows.svg)

The TC rules on the pod's VF representor are in hardware (`in_hw`):

![TC flower rules on the VF representor: in_hw](tc-in-hw.svg)

> [!WARNING] Non-offloaded traffic gets slower on a switchdev port
> Traffic that the NIC doesn't offload leaves through the port's representor, a slow software path. Veth-attached pods on the BlueField-2 tunnel reached only 0.74 Gbit/s, against 5.1 Gbit/s over the management network. Put the tunnel on the BlueField-2 only if the workloads that matter use VFs.

## VMs: not working yet

KubeVirt can attach a VF to a VM with its SR-IOV interface binding. Two things stand in the way on SUSE Virtualization:

- **VM webhook adds a second binding:** SUSE Virtualization's VirtualMachine webhook adds `bridge: {}` to every interface on a Kube-OVN network, and KubeVirt then rejects the interface for having two bindings. A bare `VirtualMachineInstance` avoids the webhook.
- **Guest kernel:** openSUSE Leap 16.1 Minimal VM image ships `kernel-default-base`, which has no `mlx5` driver. Install `kernel-default`.

With both handled, the VM starts and sees the VF, but the VF's firmware never finishes initializing inside the guest, with the same `0x83020000` error as above. That VF had been assigned to an earlier VM, which matches the create-once rule. Testing with a VF that has never been used is next.

## Troubleshooting

- **`devlink dev eswitch show` returns "Operation not supported":** the card is in DPU mode.
- **VFs disappear on their own:** an `SRIOVNetworkDevice` asks for zero VFs on that physical function. Look for objects named after representors (`eth0`, `eth1`, …).
- **New VFs take two minutes each and fail:** they were deleted and created again during the same boot. Power-cycle the node.
- **Device plugin advertises no VFs:** use `rootDevices` instead of `pfNames`, and restart the plugin after the VFs exist.
- **A VM with an `sriov` interface is rejected:** the VM webhook added `bridge: {}`. Use a bare `VirtualMachineInstance`.
- **Kube-OVN can't find the VF's network interface:** the attachment is missing `"vf_driver": "vfio-pci"`.

## Takeaways

- On BlueField-2, Kube-OVN hardware offload requires NIC mode, and the mode change needs a cold power cycle.
- Offloaded pods reached 4.4 times the throughput of the default software path on the same hardware.
- On SUSE Virtualization today, disable the PCI devices add-on for these NICs, set the tunnel interface per node, and expect to work around the VM webhook.
