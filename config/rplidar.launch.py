"""Launch the RPLidar A1 driver and the scan node for robot-lidar.service.

The driver publishes /scan_raw, exactly what the lidar measured. The scan node
(src/ros_nodes/lidar_scan_node.py) turns that into the /scan everyone reads.
If either one dies the launch ends, and systemd starts both again.

rplidar_node is a lifecycle node: "active" scans with the motor spinning,
"inactive" is idle. We only configure it here, so the lidar starts off.
robot-lidar-status activates it while the motor rail is on and deactivates it
when the rail drops; the dashboard button does the same by hand.

The package's own rplidar_with_args.launch.py re-activates the node every time
it reaches "inactive", so a deactivate is undone within a fraction of a second.
"""

from launch import LaunchDescription
from launch.actions import EmitEvent, ExecuteProcess, RegisterEventHandler, Shutdown
from launch.event_handlers import OnProcessStart
from launch.events import matches_action
from launch_ros.actions import LifecycleNode
from launch_ros.events.lifecycle import ChangeState
from lifecycle_msgs.msg import Transition


def generate_launch_description() -> LaunchDescription:
    driver_node = LifecycleNode(
        package="rplidar_driver",
        executable="rplidar_node",
        name="rplidar_node",
        namespace="",
        output="screen",
        on_exit=Shutdown(),
        remappings=[("scan", "scan_raw")],
        parameters=[
            {
                "serial_port": "/dev/rplidar",
                "serial_baudrate": 115200,
                "frame_id": "laser",
                "angle_compensate": True,
                # Only real readings. With this on, the driver draws a straight
                # line across every gap, which put a wall behind the neck that
                # the lidar never saw, and points in mid-air at every edge.
                "interpolated_rays": False,
                # the URDF owns the laser frame
                "publish_tf": False,
            }
        ],
    )
    configure_on_start = RegisterEventHandler(
        OnProcessStart(
            target_action=driver_node,
            on_start=[
                EmitEvent(
                    event=ChangeState(
                        lifecycle_node_matcher=matches_action(driver_node),
                        transition_id=Transition.TRANSITION_CONFIGURE,
                    )
                )
            ],
        )
    )
    scan_node = ExecuteProcess(
        cmd=["python3", "-m", "ros_nodes.lidar_scan_node"],
        cwd="/home/pi/robot-pet/src",
        output="screen",
        on_exit=Shutdown(),
    )
    return LaunchDescription([driver_node, configure_on_start, scan_node])
