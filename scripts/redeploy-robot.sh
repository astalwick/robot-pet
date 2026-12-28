#!/bin/bash
set -euo pipefail

REPO_DIR="${ROBOT_PET_REPO_DIR:-$HOME/robot-pet}"
# Rev of the last redeploy that finished (tests passed, services restarted).
# Restart planning diffs from here, so a redeploy that failed mid-way (e.g.
# red tests after the fast-forward) is retried on the next run instead of
# leaving services silently running stale code.
DEPLOYED_REV_FILE="${ROBOT_PET_DEPLOYED_REV_FILE:-$REPO_DIR/.git/robot-pet-deployed-rev}"
SERVICES=(
  robot-brain.service
  robot-telemetry.service
  robot-state-publisher.service
  robot-battery.service
  robot-pi-battery.service
  robot-motion.service
  robot-twist-mux.service
  robot-lidar.service
  robot-nav.service
  robot-lidar-status.service
  robot-nav-bridge.service
  robot-eyes.service
  robot-head.service
  robot-camera.service
  gamepad-teleop.service
  robot-vision.service
  robot-voice.service
  robot-sensors.service
  robot-web-dashboard.service
  robot-foxglove.service
)
STOP_SERVICES=(
  robot-foxglove.service
  robot-nav-bridge.service
  robot-lidar-status.service
  robot-nav.service
  robot-lidar.service
  robot-vision.service
  gamepad-teleop.service
  robot-twist-mux.service
  robot-camera.service
  robot-voice.service
  robot-eyes.service
  robot-head.service
  robot-sensors.service
  robot-motion.service
  robot-pi-battery.service
  robot-battery.service
  robot-state-publisher.service
  robot-telemetry.service
  robot-brain.service
)
START_SERVICES=(
  robot-brain.service
  robot-telemetry.service
  robot-state-publisher.service
  robot-sensors.service
  robot-battery.service
  robot-pi-battery.service
  robot-motion.service
  robot-twist-mux.service
  robot-lidar.service
  robot-nav.service
  robot-lidar-status.service
  robot-nav-bridge.service
  robot-eyes.service
  robot-head.service
  robot-camera.service
  gamepad-teleop.service
  robot-vision.service
  robot-voice.service
  robot-foxglove.service
)

declare -A RESTART_SERVICES=()

want_restart() {
  RESTART_SERVICES[$1]=1
}

want_all_robot_services() {
  local service
  for service in "${SERVICES[@]}"; do
    want_restart "$service"
  done
}

plan_service_restarts() {
  local path
  while IFS= read -r path; do
    [[ -z "$path" ]] && continue
    case "$path" in
      src/robot_brain.py)
        want_restart robot-brain.service
        ;;
      src/robot_telemetry.py)
        want_restart robot-telemetry.service
        want_restart robot-battery.service
        want_restart robot-pi-battery.service
        ;;
      src/telemetry/*)
        # telemetry/messages.py, socket_client.py, and paths.py are imported
        # by every service; a schema change must not leave half the fleet
        # speaking the old dialect.
        want_all_robot_services
        ;;
      src/robot_eyes.py)
        want_restart robot-eyes.service
        ;;
      src/robot_head.py)
        want_restart robot-head.service
        ;;
      src/robot_camera.py)
        want_restart robot-camera.service
        ;;
      src/robot_motion.py | src/ros_nodes/motion_node.py)
        want_restart robot-motion.service
        ;;
      src/robot_battery.py)
        want_restart robot-battery.service
        ;;
      src/robot_pi_battery.py | src/ros_nodes/pi_battery_node.py)
        want_restart robot-pi-battery.service
        ;;
      src/ros_nodes/lidar_status_node.py)
        want_restart robot-lidar-status.service
        ;;
      src/robot_nav.py | src/map_learner.py | src/ros_nodes/nav_node.py)
        want_restart robot-nav-bridge.service
        ;;
      src/ros_nodes/gamepad_teleop_node.py)
        want_restart gamepad-teleop.service
        ;;
      src/gamepad_teleop.py | src/control/* | src/robot_model.py)
        want_restart gamepad-teleop.service
        want_restart robot-motion.service
        want_restart robot-voice.service
        want_restart robot-nav-bridge.service
        ;;
      src/robot_vision.py)
        want_restart robot-vision.service
        ;;
      src/robot_sensors.py | src/ros_nodes/sensors_node.py)
        want_restart robot-sensors.service
        ;;
      src/ros_nodes/ros_messages.py)
        want_restart robot-sensors.service
        want_restart robot-motion.service
        want_restart robot-pi-battery.service
        ;;
      src/ros_nodes/service_thread.py)
        want_restart robot-sensors.service
        want_restart robot-motion.service
        want_restart gamepad-teleop.service
        want_restart robot-pi-battery.service
        ;;
      src/robot_voice.py | src/robot_voice2.py | src/robot_voice_start.py | src/voice/* | src/voice2/* | config/*_system_prompt.md | config/shared_robot_guidance.md | config/personality/*)
        want_restart robot-voice.service
        ;;
      src/robot_web_dashboard.py | src/web_dashboard_static/*)
        want_restart robot-web-dashboard.service
        ;;
      src/lib/* | pyproject.toml)
        want_all_robot_services
        ;;
      src/drivers/motor.py | src/drivers/controller.py | src/drivers/__init__.py)
        want_restart robot-brain.service
        want_restart robot-motion.service
        want_restart gamepad-teleop.service
        ;;
      src/drivers/camera.py)
        want_restart robot-camera.service
        want_restart robot-vision.service
        ;;
      src/drivers/range.py)
        want_restart robot-sensors.service
        ;;
      src/drivers/head.py)
        want_restart robot-head.service
        ;;
      src/drivers/ups_hat_e.py)
        want_restart robot-pi-battery.service
        ;;
      src/drivers/respeaker.py)
        want_restart robot-voice.service
        ;;
      src/drivers/imu.py)
        want_restart robot-sensors.service
        ;;
      src/drivers/*)
        want_restart robot-brain.service
        want_restart gamepad-teleop.service
        want_restart robot-camera.service
        want_restart robot-vision.service
        want_restart robot-voice.service
        ;;
      src/config/sensors.py)
        want_restart robot-sensors.service
        want_restart robot-motion.service
        ;;
      src/config/drive_tuning.py)
        want_restart gamepad-teleop.service
        want_restart robot-motion.service
        want_restart robot-web-dashboard.service
        ;;
      src/config/localization.py)
        want_restart robot-nav-bridge.service
        want_restart robot-web-dashboard.service
        ;;
      src/config/*)
        want_restart gamepad-teleop.service
        want_restart robot-vision.service
        want_restart robot-voice.service
        want_restart robot-sensors.service
        want_restart robot-web-dashboard.service
        ;;
      urdf/robot.urdf | scripts/generate-urdf.py)
        want_restart robot-state-publisher.service
        ;;
      config/twist_mux.yaml)
        want_restart robot-twist-mux.service
        ;;
      config/nav.launch.py | config/nav2.yaml | config/nav2-mapping.yaml | config/nav2_navigate_to_pose.xml | config/slam_toolbox.yaml | config/keepout-empty.*)
        want_restart robot-nav.service
        ;;
      config/rplidar.launch.py | src/ros_nodes/lidar_scan_node.py)
        want_restart robot-lidar.service
        ;;
      scripts/ros-node.sh)
        # every ROS node runs through this wrapper
        want_restart robot-sensors.service
        want_restart robot-motion.service
        want_restart gamepad-teleop.service
        want_restart robot-pi-battery.service
        want_restart robot-lidar-status.service
        want_restart robot-nav-bridge.service
        ;;
      systemd/*)
        # a unit deleted from the repo is retired by install-service.sh instead
        if [[ -f "$path" ]]; then
          want_restart "$(basename "$path")"
        fi
        ;;
    esac
  done
}

echo "== Robo-Pet redeploy =="
echo "repo: $REPO_DIR"
echo ""

cd "$REPO_DIR"

if [[ -n "$(git status --porcelain)" ]]; then
  echo "Refusing to redeploy: working tree has local changes."
  echo "Commit, stash, or discard them before redeploying."
  exit 1
fi

echo "Fetching latest changes..."
git fetch --prune

old_rev="$(git rev-parse HEAD)"
branch="$(git rev-parse --abbrev-ref HEAD)"
upstream="$(git rev-parse --abbrev-ref --symbolic-full-name "@{u}")"
local_rev="$(git rev-parse "$branch")"
upstream_rev="$(git rev-parse "$upstream")"
base_rev="$(git merge-base "$branch" "$upstream")"

baseline_rev="$old_rev"
if [[ -f "$DEPLOYED_REV_FILE" ]]; then
  baseline_rev="$(cat "$DEPLOYED_REV_FILE")"
fi

if [[ "$local_rev" == "$upstream_rev" ]]; then
  if [[ "$baseline_rev" == "$local_rev" ]]; then
    echo "Already up to date on $branch."
    exit 0
  fi
  echo "Retrying deploy on $branch: the last redeploy did not finish."
elif [[ "$local_rev" == "$base_rev" ]]; then
  echo "Fast-forwarding $branch from $upstream..."
  git merge --ff-only "$upstream"
else
  echo "Refusing to redeploy: $branch has diverged from $upstream."
  echo "Resolve the branch state manually, then redeploy."
  exit 1
fi

new_rev="$(git rev-parse HEAD)"
# --no-renames: a unit renamed in the repo must show up as deleted + added so
# the old one is retired
changed_files="$(git diff --no-renames --name-only "$baseline_rev" "$new_rev")"
echo "Deploying $baseline_rev -> $new_rev"
echo ""

need_pip=0
systemd_changed=0
while IFS= read -r path; do
  [[ -z "$path" ]] && continue
  if [[ "$path" == pyproject.toml ]]; then
    need_pip=1
  fi
  if [[ "$path" == systemd/* ]]; then
    systemd_changed=1
  fi
done <<< "$changed_files"

plan_service_restarts <<< "$changed_files"

if [[ "$need_pip" -eq 1 ]]; then
  echo "Installing Python package metadata and dependencies..."
  "$REPO_DIR/.venv/bin/python" -m pip install -e "$REPO_DIR"
  echo ""
fi

echo "Running tests..."
"$REPO_DIR/.venv/bin/python" -m unittest discover tests
echo ""

if [[ "$systemd_changed" -eq 1 ]]; then
  echo "Installing changed systemd units..."
  while IFS= read -r path; do
    [[ "$path" == systemd/* ]] || continue
    service="$(basename "$path")"
    sudo -n "$REPO_DIR/scripts/install-service.sh" "$service"
    if [[ -f "$path" ]]; then
      echo "enabling $service"
      sudo systemctl enable "$service"
    fi
  done <<< "$changed_files"
  sudo systemctl daemon-reload
  echo ""
fi

if [[ ${#RESTART_SERVICES[@]} -eq 0 ]]; then
  echo "No robot services need a restart for this commit."
else
  echo "Restarting robot services..."
  for service in "${STOP_SERVICES[@]}"; do
    if [[ -n "${RESTART_SERVICES[$service]:-}" ]]; then
      echo "stopping $service"
      sudo systemctl stop "$service"
    fi
  done
  for service in "${START_SERVICES[@]}"; do
    if [[ -n "${RESTART_SERVICES[$service]:-}" ]]; then
      echo "starting $service"
      sudo systemctl start "$service"
    fi
  done
  if [[ -n "${RESTART_SERVICES[robot-web-dashboard.service]:-}" ]]; then
    if [[ -n "${ROBOT_PET_REDEPLOY_STATUS_FILE:-}" ]]; then
      redeploy_status_dir="$(dirname "$ROBOT_PET_REDEPLOY_STATUS_FILE")"
      redeploy_status_tmp="$redeploy_status_dir/.redeploy-status.$$"
      mkdir -p "$redeploy_status_dir"
      printf '{"last_result":"success","last_message":"Redeploy complete.","restart_dashboard":true}\n' > "$redeploy_status_tmp"
      mv "$redeploy_status_tmp" "$ROBOT_PET_REDEPLOY_STATUS_FILE"
      echo "robot-web-dashboard.service will restart when redeploy finishes"
    else
      echo "restarting robot-web-dashboard.service"
      sudo systemctl restart --no-block robot-web-dashboard.service
    fi
  fi
  echo ""
fi

printf '%s\n' "$new_rev" > "$DEPLOYED_REV_FILE"
echo "Redeploy complete."
