"""CloudLab profile for Ilúvatar posted-pricing / sched_ext experiments.

Supports 1-node (all-in-one) or 2-node (worker + loadgen over private LAN)
bare-metal topologies booting from a single custom disk image.
"""

import geni.portal as portal
import geni.rspec.pg as pg

pc = portal.Context()

pc.defineParameter(
    "node_count",
    "Number of bare-metal nodes (1=all-in-one, 2=worker + loadgen)",
    portal.ParameterType.INTEGER,
    1,
    legalValues=[(1, "1 node (all-in-one)"), (2, "2 nodes (worker + loadgen)")],
)
pc.defineParameter(
    "node_type",
    "CloudLab hardware type (leave empty for any available)",
    portal.ParameterType.STRING,
    "",
)
pc.defineParameter(
    "disk_image",
    "Disk image URN (replace with your custom snapshot URN after Create Disk Image)",
    portal.ParameterType.STRING,
    "urn:publicid:IDN+emulab.net+image+emulab-ops//UBUNTU24-64-STD",
)
pc.defineParameter(
    "temp_disk_gb",
    "Temporary local blockstore mounted at /mydata (GB, 0 to disable)",
    portal.ParameterType.INTEGER,
    100,
)
pc.defineParameter(
    "run_boot_setup",
    "Run /opt/iluvatar/pp-expts/cloudlab/boot-setup.sh automatically on boot",
    portal.ParameterType.BOOLEAN,
    True,
)

params = pc.bindParameters()
request = pc.makeRequestRSpec()

roles = ["worker"] if params.node_count == 1 else ["worker", "loadgen"]
lan = request.LAN("exp-lan") if params.node_count == 2 else None

for idx, name in enumerate(roles, start=1):
    node = request.RawPC(name)
    if params.node_type:
        node.hardware_type = params.node_type
    node.disk_image = params.disk_image

    if params.temp_disk_gb > 0:
        bs = node.Blockstore(f"bs-{name}", "/mydata")
        bs.size = f"{params.temp_disk_gb}GB"

    if lan is not None:
        iface = node.addInterface(f"if-{name}")
        iface.addAddress(pg.IPv4Address(f"10.10.1.{idx}", "255.255.255.0"))
        lan.addInterface(iface)

    if params.run_boot_setup:
        node.addService(
            pg.Execute(
                shell="bash",
                command=(
                    "if [ -x /opt/iluvatar/pp-expts/cloudlab/boot-setup.sh ]; then "
                    "sudo bash /opt/iluvatar/pp-expts/cloudlab/boot-setup.sh "
                    "> /var/log/iluvatar-boot-setup.log 2>&1; "
                    "fi"
                ),
            )
        )

pc.printRequestRSpec(request)
