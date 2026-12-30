#!/usr/bin/env bash
# Copyright 2026 The S-Go Authors. All rights reserved.
# Use of this source code is governed by a BSD-style
# license that can be found in the LICENSE file.
#
# ec2.sh — Build and test S-Go on an ephemeral x86_64 Linux EC2 spot instance
# (adapted from zcdb's tools/ec2/host.sh and tools/gate/ec2.sh), keeping the
# local laptop free of Go/S-Go build caches and worktrees.
#
# Commands:
#   price                   current spot price per AZ for the default type
#   prices                  cheapest type and AZ per candidate region
#   best [--pin] [--refresh]
#                           rank regions by spot placement score, then price
#   pin <region> | unpin    set or clear the pinned default region
#   up                      launch a one-time spot host (never on-demand)
#   deploy [--committed] [--no-build]
#                           sync repo onto host (clones/fetches from GitHub,
#                           ships unpushed commits via git bundle + dirty files
#                           unless --committed), then runs build-stage0.sh
#   exec <cmd...>           run a command synchronously inside ~/sgolang
#   run <cmd...>            run a command in tmux 'sgo' (logs to ~/sgo.log)
#   log                     tail ~/sgo.log
#   ssh [cmd...]            open a shell or run a command on the host
#   gate [--fast] [--image] [--keep]
#                           one-shot spot gate on HEAD (committed state):
#                           up, deploy --committed, run all spec/conformance/
#                           stdlib/diff/runtime checks in tmux, save log under
#                           .work/ec2-runs/<sha>.log, print PASS or FAIL, and
#                           terminate the host (with automatic spot-reclaim retry)
#   image [--keep]          snapshot host (repo, bootstrap, stage0, runtime-lane)
#                           as this region's warm AMI (retires previous unless --keep)
#   images                  list sgo-dev AMIs in this region
#   cleanup [--all] [--dry-run] [--region <r>]
#                           prune old sgo-dev AMIs and orphaned snapshots
#   list                    list sgo-dev instances in this region
#   down [--all [--force]]  terminate this slot's host (--all: all in this slot)
#   sweep [--terminate]     find (or terminate) sgo-dev instances in all regions
#
# Safety (4-layer auto-termination):
#   1. `gate` installs EXIT/INT/TERM/HUP traps that call `down` (falling back
#      to `sudo -n shutdown -h now` over SSH if AWS credentials expired).
#   2. `gate`'s remote script schedules `shutdown -h +20` when its run ends.
#   3. Every instance schedules `shutdown -h +$((SGO_EC2_MAX_HOURS * 60))` at
#      boot with InstanceInitiatedShutdownBehavior=terminate and
#      DeleteOnTermination=true on the root gp3 EBS volume.
#   4. `sweep --terminate` terminates any stray instances across all regions.
#
# Environment:
#   SGO_EC2_TYPE        instance types tried in order (default:
#                       "c7a.4xlarge m7a.4xlarge c6i.4xlarge c6a.4xlarge c7a.8xlarge")
#   SGO_EC2_REGIONS     candidate regions (default:
#                       "us-east-2 us-west-2 eu-north-1 eu-west-2 eu-west-1")
#   SGO_EC2_REGION      override region when no host is up (default: pinned or us-east-2)
#   SGO_EC2_REPO        public GitHub clone URL
#                       (default: "https://github.com/carlopires/sgolang.git")
#   SGO_EC2_MAX_HOURS   lifetime cap in hours (default: 3)
#   SGO_EC2_VOLUME_GB   root gp3 volume size in GiB (default: 40)
#   SGO_EC2_KEY         SSH private key path (default: ~/.ssh/id_ed25519)
#   SGO_EC2_KEY_NAME    AWS key pair name (default: sgo-dev)
#   SGO_EC2_SG_NAME     AWS security group name (default: sgo-dev)
#   SGO_EC2_SSH_CIDR    extra SSH ingress CIDR (e.g. behind carrier-grade NAT)
#   SGO_EC2_SLOT        per-worktree slot name (default: basename of checkout)
#   SGO_EC2_AMI         set to "ubuntu" to ignore warm AMIs
#   SGO_EC2_RETRIES     spot reclaim retries for `gate` (default: 2)
#   SGO_EC2_GRACE_MIN   minutes after `gate` finishes before host self-terminates (default: 20)
set -euo pipefail

# Run from a private copy so editing this script or switching branches mid-run
# cannot shift what bash reads next.
if [ -z "${SGO_EC2_HERE:-}" ]; then
  SGO_EC2_HERE=$(cd "$(dirname "$0")" && pwd)
  copy=$(mktemp "${TMPDIR:-/tmp}/sgo-ec2.XXXXXX")
  cp "$0" "$copy"
  SGO_EC2_HERE=$SGO_EC2_HERE SGO_EC2_COPY=$copy exec bash "$copy" "$@"
fi
if [ "$0" != "${SGO_EC2_COPY:-}" ]; then
  echo "ec2.sh: SGO_EC2_HERE is set for a script that is not its copy ($0): unset it" >&2
  exit 2
fi
rm -f "$0"
HERE=$SGO_EC2_HERE
unset SGO_EC2_HERE SGO_EC2_COPY

case ${SGO_EC2_MARKET:-spot} in
  spot) ;;
  *)
    echo "ec2.sh: EC2 runs use spot instances only (on-demand is disabled)" >&2
    exit 2
    ;;
esac

NAME=sgo-dev
LOG=sgo.log
DEFAULT_TYPES="c7a.4xlarge m7a.4xlarge c6i.4xlarge c6a.4xlarge c7a.8xlarge"
TYPES=${SGO_EC2_TYPE:-$DEFAULT_TYPES}
TYPE=${TYPES%% *}
REPO_URL=${SGO_EC2_REPO:-https://github.com/carlopires/sgolang.git}
MAX_HOURS=${SGO_EC2_MAX_HOURS:-3}
VOLUME=${SGO_EC2_VOLUME_GB:-40}
KEY=${SGO_EC2_KEY:-$HOME/.ssh/id_ed25519}
KEY_NAME=${SGO_EC2_KEY_NAME:-$NAME}
SG_NAME=${SGO_EC2_SG_NAME:-$NAME}
REGIONS=${SGO_EC2_REGIONS:-us-east-2 us-west-2 eu-north-1 eu-west-2 eu-west-1}

ROOT=$(git -C "$HERE" rev-parse --show-toplevel)
COMMON_GIT=$(git -C "$ROOT" rev-parse --git-common-dir)
case "$COMMON_GIT" in
  /*) COMMON_ROOT=$(cd "$COMMON_GIT/.." && pwd) ;;
  *) COMMON_ROOT=$(cd "$ROOT/$COMMON_GIT/.." && pwd) ;;
esac
SHARED=$COMMON_ROOT/.work/ec2
SLOT=${SGO_EC2_SLOT:-$(basename "$ROOT")}
OWNER=${SLOT//\//-}
BRANCH=$(git -C "$ROOT" symbolic-ref --short HEAD 2>/dev/null || git -C "$ROOT" rev-parse --short HEAD)
STATE=$ROOT/.work/ec2-host/$OWNER
mkdir -p "$SHARED" "$STATE"

if [ -f "$STATE/region" ]; then
  REGION=$(cat "$STATE/region")
  [ -z "${SGO_EC2_REGION:-}" ] || [ "$SGO_EC2_REGION" = "$REGION" ] ||
    echo "ec2.sh: slot '$OWNER' has a host in $REGION; using that region" >&2
elif [ -n "${SGO_EC2_REGION:-}" ]; then
  REGION=$SGO_EC2_REGION
elif [ -f "$SHARED/pinned-region" ]; then
  REGION=$(cat "$SHARED/pinned-region")
else
  REGION=us-east-2
fi

aws_() { aws --region "$REGION" --output text "$@"; }
die() { echo "ec2.sh: $*" >&2; exit 1; }
host() { [ -f "$STATE/ip" ] || die "no host (run: sgo/scripts/ec2.sh up)"; echo "ubuntu@$(cat "$STATE/ip")"; }

ssh_() {
  local rc=0
  ssh -i "$KEY" -o BatchMode=yes -o ConnectTimeout=10 -o ServerAliveInterval=30 \
    -o StrictHostKeyChecking=accept-new -o UserKnownHostsFile="$STATE/known_hosts" \
    "$(host)" "$@" || rc=$?
  if [ "$rc" = 255 ] && [ -z "${SSH_RETRIED:-}" ]; then
    ensure_sg >/dev/null
    SSH_RETRIED=1 ssh_ "$@"
    return
  fi
  return "$rc"
}

cmd_price() {
  aws_ ec2 describe-spot-price-history --instance-types "$TYPE" \
    --product-descriptions Linux/UNIX --start-time "$(date -u +%Y-%m-%dT%H:%M:%S)" \
    --query 'SpotPriceHistory[].[AvailabilityZone,SpotPrice]' | sort -k2 -n
}

region_cheapest() {
  # shellcheck disable=SC2086
  aws --region "$1" --output text ec2 describe-spot-price-history \
    --instance-types $TYPES --product-descriptions Linux/UNIX \
    --start-time "$(date -u +%Y-%m-%dT%H:%M:%S)" \
    --query 'SpotPriceHistory[].[SpotPrice,InstanceType,AvailabilityZone]' 2>/dev/null |
    sort -n | head -1 | tr '\t' ' '
}

pinned() { cat "$SHARED/pinned-region" 2>/dev/null || true; }

cmd_prices() {
  local r c
  for r in $REGIONS; do
    c=$(region_cheapest "$r")
    printf "%-14s %s\n" "$r" "${c:-no spot price for $TYPES}"
  done | sort -k2 -n
}

cmd_best() {
  local pin=0 refresh=0 a r s c age cache=$SHARED/best.txt key="$TYPES|$REGIONS"
  for a in "$@"; do
    case $a in
      --pin) pin=1 ;;
      --refresh) refresh=1 ;;
      *) die "usage: best [--pin] [--refresh]" ;;
    esac
  done
  age=999999
  if [ -f "$cache" ]; then
    age=$(($(date +%s) - $(stat -c %Y "$cache" 2>/dev/null || stat -f %m "$cache")))
  fi
  if [ $refresh = 1 ] || [ "$age" -gt 3600 ] || [ "$(head -1 "$cache")" != "$key" ]; then
    local scores
    # shellcheck disable=SC2086
    scores=$(aws --region us-east-2 --output text ec2 get-spot-placement-scores \
      --instance-types $TYPES --target-capacity 1 --region-names $REGIONS \
      --query 'SpotPlacementScores[].[Region,Score]')
    {
      echo "$key"
      for r in $REGIONS; do
        s=$(echo "$scores" | awk -v r="$r" '$1 == r {print $2}')
        c=$(region_cheapest "$r")
        [ -n "$c" ] || { s=0; c="9999 - -"; }
        echo "$r ${s:-0} $c"
      done | sort -k2,2nr -k3,3n
    } >"$cache.tmp"
    mv "$cache.tmp" "$cache"
    age=0
  fi
  printf "%-14s %5s %9s  %-13s %s   (%s, %d min old)\n" region score '$/h' type zone \
    "$TYPES" $((age / 60))
  tail -n +2 "$cache" | while read -r r s p t z; do
    [ "$p" = 9999 ] && p=-
    printf "%-14s %5s %9s  %-13s %s%s\n" "$r" "$s" "$p" "$t" "$z" \
      "$([ "$r" = "$(pinned)" ] && echo '   <- pinned')"
  done
  if [ $pin = 1 ]; then
    cmd_pin "$(sed -n 2p "$cache" | awk '{print $1}')"
  fi
}

cmd_pin() {
  [ -n "${1:-}" ] || die "usage: pin <region>"
  echo "$1" >"$SHARED/pinned-region"
  echo "pinned $1 (used when no host is up and SGO_EC2_REGION is unset)"
}

user_data() {
  cat <<EOF
#!/bin/bash
set -ux
shutdown -h +$((MAX_HOURS * 60)) "$NAME lifetime cap"
export DEBIAN_FRONTEND=noninteractive
if ! dpkg -s build-essential git python3 jq tmux rsync file curl >/dev/null 2>&1; then
  apt-get update -q
  apt-get install -yq build-essential git python3 jq tmux rsync file curl
fi
EOF
}

ensure_key() {
  [ -f "$KEY.pub" ] || die "SSH public key not found: $KEY.pub (set SGO_EC2_KEY)"
  aws_ ec2 describe-key-pairs --key-names "$KEY_NAME" >/dev/null 2>&1 ||
    aws_ ec2 import-key-pair --key-name "$KEY_NAME" \
      --public-key-material "fileb://$KEY.pub" \
      --tag-specifications "ResourceType=key-pair,Tags=[{Key=project,Value=$NAME}]" >/dev/null
}

ensure_sg() {
  local vpc sg here want have c
  vpc=$(aws_ ec2 describe-vpcs --filters Name=is-default,Values=true \
    --query 'Vpcs[0].VpcId')
  [ "$vpc" != None ] || die "no default VPC in $REGION"
  sg=$(aws_ ec2 describe-security-groups \
    --filters "Name=group-name,Values=$SG_NAME" "Name=vpc-id,Values=$vpc" \
    --query 'SecurityGroups[0].GroupId')
  if [ "$sg" = None ]; then
    sg=$(aws_ ec2 create-security-group --group-name "$SG_NAME" --vpc-id "$vpc" \
      --description "$NAME host: ssh from the dev machine" \
      --tag-specifications "ResourceType=security-group,Tags=[{Key=project,Value=$NAME}]" \
      --query GroupId)
  fi
  here=$(for u in https://checkip.amazonaws.com https://api.ipify.org https://icanhazip.com \
    https://ifconfig.me; do curl -4 -fsS --max-time 5 "$u" 2>/dev/null; echo; done |
    grep -E '^[0-9]+(\.[0-9]+){3}$' | sort -u | sed 's|$|/32|' | tr '\n' ' ')
  [ -n "$here" ] || die "no public IPv4 address from any checkip service"
  want="$here ${SGO_EC2_SSH_CIDR:-}"
  have=$(aws_ ec2 describe-security-groups --group-ids "$sg" \
    --query 'SecurityGroups[0].IpPermissions[?FromPort==`22`].IpRanges[].CidrIp') ||
    die "cannot list $sg's ssh sources"
  [ "$have" != None ] || have=""
  have=$(echo $have)
  for c in $have; do
    case " $want " in *" $c "*) continue ;; esac
    aws_ ec2 revoke-security-group-ingress --group-id "$sg" --protocol tcp \
      --port 22 --cidr "$c" >/dev/null || die "cannot revoke $c on $sg"
    echo "revoked stale ssh source $c on $sg" >&2
  done
  for c in $want; do
    case " $have " in *" $c "*) continue ;; esac
    aws_ ec2 authorize-security-group-ingress --group-id "$sg" --protocol tcp \
      --port 22 --cidr "$c" >/dev/null || die "cannot authorize $c on $sg"
  done
  echo "$sg"
}

SPOT_UNAVAILABLE='InsufficientInstanceCapacity|InsufficientCapacity|MaxSpotInstanceCountExceeded|SpotMaxPriceTooLow'

launch_spot() {
  local arch ami az subnet code err=$STATE/launch-error
  local opts=(--instance-market-options 'MarketType=spot,SpotOptions={SpotInstanceType=one-time,InstanceInterruptionBehavior=terminate}')
  : >"$STATE/launch-errors"
  id=""
  for TYPE in $TYPES; do
    arch=$(aws_ ec2 describe-instance-types --instance-types "$TYPE" \
      --query 'InstanceTypes[0].ProcessorInfo.SupportedArchitectures[0]')
    [ "$arch" = arm64 ] && arch=arm64 || arch=amd64
    ami=""
    if [ "${SGO_EC2_AMI:-}" != ubuntu ] && [ -f "$SHARED/image-$REGION" ]; then
      ami=$(cat "$SHARED/image-$REGION")
      if [ "$(aws_ ec2 describe-images --image-ids "$ami" \
        --query 'Images[0].[State,Architecture]' 2>/dev/null)" != "available	${arch/amd64/x86_64}" ]; then
        ami=""
      fi
    fi
    if [ -z "$ami" ] && [ "${SGO_EC2_AMI:-}" != ubuntu ]; then
      ami=$(aws_ ec2 describe-images --owners self --filters "Name=tag:project,Values=$NAME" \
        Name=state,Values=available "Name=architecture,Values=${arch/amd64/x86_64}" \
        --query 'sort_by(Images,&CreationDate)[-1].ImageId' 2>/dev/null || true)
      [ "$ami" != None ] || ami=""
      if [ -n "$ami" ]; then
        echo "$ami" >"$SHARED/image-$REGION"
      else
        echo "no $NAME image in $REGION for $arch; using Ubuntu 24.04" >&2
      fi
    fi
    [ -n "$ami" ] || ami=$(aws_ ssm get-parameter --query Parameter.Value --name \
      "/aws/service/canonical/ubuntu/server/24.04/stable/current/$arch/hvm/ebs-gp3/ami-id")
    for az in $(cmd_price | awk '{print $1}'); do
      if [ -n "${SGO_EC2_AVOID:-}" ] && grep -qx "$TYPE $az" "$SGO_EC2_AVOID" 2>/dev/null; then
        echo "  skipping $TYPE in $az (reclaimed this round)" >&2
        continue
      fi
      subnet=$(aws_ ec2 describe-subnets --filters "Name=availability-zone,Values=$az" \
        Name=default-for-az,Values=true --query 'Subnets[0].SubnetId')
      [ "$subnet" != None ] || continue
      echo "launching $TYPE (spot, $arch, $ami) in $az for slot '$OWNER' ($BRANCH) ..."
      if id=$(aws_ ec2 run-instances --image-id "$ami" --instance-type "$TYPE" \
        --key-name "$KEY_NAME" --security-group-ids "$sg" --subnet-id "$subnet" \
        "${opts[@]}" \
        --instance-initiated-shutdown-behavior terminate \
        --block-device-mappings "${bdm[@]}" \
        --metadata-options HttpTokens=required \
        --tag-specifications "ResourceType=instance,Tags=[{Key=Name,Value=$NAME-$OWNER},{Key=project,Value=$NAME},{Key=owner,Value=$OWNER},{Key=branch,Value=$BRANCH},{Key=market,Value=spot}]" \
        "ResourceType=volume,Tags=[{Key=project,Value=$NAME},{Key=owner,Value=$OWNER}]" \
        --user-data "file://$ud" --query 'Instances[0].InstanceId' 2>"$err"); then
        echo "$TYPE $az" >"$STATE/placement"
        return 0
      fi
      id=""
      code=$(sed -n 's/.*An error occurred (\([A-Za-z.]*\)).*/\1/p' "$err" | head -1)
      echo "  failed: ${code:-$(tr '\n' ' ' <"$err" | cut -c1-200)}" >&2
      echo "${code:-Unknown}" >>"$STATE/launch-errors"
    done
  done
  return 1
}

cmd_up() {
  if [ -f "$STATE/id" ]; then
    local st
    st=$(aws_ ec2 describe-instances --instance-ids "$(cat "$STATE/id")" \
      --query 'Reservations[0].Instances[0].State.Name' 2>/dev/null || echo gone)
    case $st in pending | running) die "already up: $(cat "$STATE/id") ($st)" ;; esac
  fi
  ensure_key
  local sg ud id="" bdm=() why i
  bdm=("DeviceName=/dev/sda1,Ebs={VolumeSize=$VOLUME,VolumeType=gp3,DeleteOnTermination=true}")
  sg=$(ensure_sg)
  ud=$STATE/user-data.sh
  user_data >"$ud"
  if ! launch_spot; then
    if grep -qxE "$SPOT_UNAVAILABLE" "$STATE/launch-errors"; then
      why=$(sort "$STATE/launch-errors" | uniq -c | awk '{printf "%s%s x%d", (NR > 1 ? ", " : ""), $2, $1}')
      die "no spot in $REGION for: $TYPES ($why); spot only — try another type or region (ec2.sh best)"
    fi
    die "spot launch failed, not for lack of spot: $(sort -u "$STATE/launch-errors" | tr '\n' ' ')"
  fi
  echo "$id" >"$STATE/id"
  echo "$REGION" >"$STATE/region"
  rm -f "$STATE/known_hosts"
  aws_ ec2 wait instance-running --instance-ids "$id"
  aws_ ec2 describe-instances --instance-ids "$id" \
    --query 'Reservations[0].Instances[0].PublicIpAddress' >"$STATE/ip"
  echo "$id (spot) running at $(cat "$STATE/ip"); terminates itself after ${MAX_HOURS}h"
  for i in $(seq 1 150); do ssh_ true 2>/dev/null && break; sleep 2; done
  ssh_ 'cloud-init status --wait >/dev/null; cloud-init status; uname -m; nproc; free -h | awk "/^Mem:/{print \$2 \" RAM\"}"; df -h / | tail -1'
}

# Sync the repository onto ~/sgolang:
#  1. Clone full history from GitHub once (keeps upstream pin 2aae1000ea1d for
#     license-audit, generated-twin-check, build-reference, and runtime-lane).
#  2. Fetch origin, and if local HEAD is not on the remote yet, ship only the
#     missing commits as an incremental git bundle over SSH.
#  3. Unless --committed, overlay any dirty/untracked local working-tree files
#     (and remove locally deleted tracked files) so WIP edits build/test
#     without pushing.
#  4. Unless --no-build, build stage-0 (sgo/scripts/build-stage0.sh).
cmd_deploy() {
  local committed=0 build=1 a sha short remote_has bundle del_list sync_list
  for a in "$@"; do
    case $a in
      --committed) committed=1 ;;
      --no-build) build=0 ;;
      *) die "usage: deploy [--committed] [--no-build]" ;;
    esac
  done
  if [ "$committed" = 1 ] && [ -n "$(git -C "$ROOT" status --porcelain)" ]; then
    die "uncommitted changes: deploy --committed requires a clean tree"
  fi
  sha=$(git -C "$ROOT" rev-parse HEAD)
  short=${sha:0:10}

  # Ensure full clone exists and fetch latest from GitHub.
  ssh_ "if [ ! -d ~/sgolang/.git ]; then
      git clone $(printf %q "$REPO_URL") ~/sgolang
    else
      git -C ~/sgolang fetch --prune origin
    fi"

  # Ship unpushed commits via incremental git bundle if the remote doesn't have HEAD.
  if ! ssh_ "git -C ~/sgolang cat-file -e $sha^{commit}" 2>/dev/null; then
    bundle=$(mktemp "${TMPDIR:-/tmp}/sgo-bundle.XXXXXX")
    local base
    base=$(git -C "$ROOT" merge-base HEAD origin/main 2>/dev/null || true)
    if [ -n "$base" ] && ssh_ "git -C ~/sgolang cat-file -e $base^{commit}" 2>/dev/null; then
      git -C "$ROOT" bundle create "$bundle" "${base}..HEAD" >/dev/null
    else
      git -C "$ROOT" bundle create "$bundle" HEAD >/dev/null
    fi
    scp -q -i "$KEY" -o UserKnownHostsFile="$STATE/known_hosts" "$bundle" "$(host):head.bundle"
    rm -f "$bundle"
    ssh_ "git -C ~/sgolang fetch ~/head.bundle HEAD && rm -f ~/head.bundle"
  fi

  # Reset remote checkout cleanly to HEAD (preserving untracked pkg/ build outputs).
  ssh_ "cd ~/sgolang && git checkout --force --detach $sha && git clean -fdx -e /pkg"

  # Overlay uncommitted local changes when not --committed.
  if [ "$committed" = 0 ]; then
    sync_list=$(mktemp "${TMPDIR:-/tmp}/sgo-sync.XXXXXX")
    del_list=$(mktemp "${TMPDIR:-/tmp}/sgo-del.XXXXXX")
    git -C "$ROOT" diff --name-only --diff-filter=D HEAD >"$del_list"
    {
      git -C "$ROOT" diff --name-only --diff-filter=ACMR HEAD
      git -C "$ROOT" ls-files --others --exclude-standard
    } | sort -u >"$sync_list"
    if [ -s "$del_list" ]; then
      ssh_ "cd ~/sgolang && xargs -r rm -f" <"$del_list"
    fi
    if [ -s "$sync_list" ]; then
      rsync -a --files-from="$sync_list" -e "ssh -i $KEY -o UserKnownHostsFile=$STATE/known_hosts" \
        "$ROOT/" "$(host):sgolang/"
      echo "synced $(wc -l <"$sync_list" | tr -d ' ') dirty/untracked file(s) onto $short"
    fi
    rm -f "$sync_list" "$del_list"
  fi

  if [ "$build" = 1 ]; then
    ssh_ "cd ~/sgolang && sgo/scripts/build-stage0.sh"
  fi
  echo "deployed $short"
}

cmd_exec() {
  [ $# -gt 0 ] || die "usage: exec <command...>"
  local cmd="" a
  for a in "$@"; do
    cmd="$cmd $(printf %q "$a")"
  done
  ssh_ "cd ~/sgolang &&$cmd"
}

cmd_run() {
  [ $# -gt 0 ] || die "usage: run <command...>"
  local cmd="" a
  for a in "$@"; do
    cmd="$cmd $(printf %q "$a")"
  done
  ssh_ "tmux kill-session -t sgo 2>/dev/null || true; tmux new-session -d -s sgo \
    'cd ~/sgolang && ($cmd) > ~/$LOG 2>&1; rc=\$?; echo \"run-done rc=\$rc\" >> ~/$LOG'"
  echo "running in tmux 'sgo'; follow with: sgo/scripts/ec2.sh log"
}

# Build the remote gate script (mirrors sgo-spec.yml + sgo-w00.yml + sgo-runtime.yml).
write_gate_script() {
  local fast=$1 grace=$2
  cat <<EOF
#!/usr/bin/env bash
set -uo pipefail
grace=$grace
bye() { sudo -n shutdown -h +"$grace" "sgo-dev gate: round over" >/dev/null 2>&1 || true; }
trap bye EXIT

start_ts=\$(date +%s)
plat="\$(uname -s | tr A-Z a-z)_\$(uname -m | sed 's/x86_64/amd64/;s/aarch64/arm64/')"
export SGO="\$PWD/pkg/tool/\$plat/sgo"
echo "=== sgo gate start \$(date -u +%FT%TZ) on \$(uname -m) \$(nproc) vCPU (\$(git rev-parse --short HEAD)) ==="

fail=0
run_step() {
  local label=\$1; shift
  local t0=\$(date +%s)
  echo "--- [\$label] ---"
  if "\$@"; then
    echo "OK [\$label] (\$(( \$(date +%s) - t0 ))s)"
  else
    echo "FAIL [\$label] (\$(( \$(date +%s) - t0 ))s)"
    fail=1
  fi
}

run_step "spec-tool"        sgo/scripts/spec-tool.py check
run_step "inventory-check"  sgo/scripts/inventory-check.py
run_step "tcb-manifest"     sgo/scripts/tcb-manifest.py
run_step "std-manifest"     sgo/scripts/std-manifest.py
run_step "std-api-check"    sgo/scripts/std-api-check.py
run_step "generated-twin"   sgo/scripts/generated-twin-check.py
run_step "adoption-check"   sgo/scripts/adoption-check.py
run_step "policy-report"    sgo/scripts/policy-report.py
run_step "license-audit"    sgo/scripts/license-audit.py
run_step "guarantee-check"  sgo/scripts/guarantee-check.py
run_step "guarantee-self"   sgo/scripts/guarantee-check.py --selftest
run_step "lock-alloc"       sgo/scripts/lock-alloc-check.py
run_step "res-kind"         bash -c 'sgo/scripts/res-kind-check.py && sgo/scripts/res-kind-check.py --selftest'
run_step "conformance-val"  bash -c 'sgo/scripts/conformance.py validate && sgo/scripts/conformance.py selftest'
run_step "conformance-run"  sgo/scripts/conformance.py run --sgo "\$SGO" --pending sgo/testdata/conformance-pending.json
run_step "test-std"         sgo/scripts/test-std.py
run_step "test-std-diff"    sgo/scripts/test-std-diff.py --seed 1
run_step "test-std-netip"   sgo/scripts/test-std-netip.py --seed 1
run_step "test-std-url"     sgo/scripts/test-std-url.py --seed 1
run_step "test-std-json"    sgo/scripts/test-std-json.py --seed 1
run_step "test-std-http"    sgo/scripts/test-std-http.py
run_step "test-http-live"   sgo/scripts/test-http-live.py
run_step "test-std-ws"      sgo/scripts/test-std-ws.py --seed 1
run_step "test-tls-server"  sgo/scripts/test-tls-server.py
run_step "test-udp"         sgo/scripts/test-udp.py
run_step "test-quic-h3"     sgo/scripts/test-quic-h3.py
run_step "test-examples"    sgo/scripts/test-examples.py --sgo "\$SGO"
run_step "test-lab"         sgo/scripts/test-lab.py
run_step "test-modules"     sgo/scripts/test-modules.py
run_step "test-flags"       sgo/scripts/test-flags.py
run_step "test-tcb"         sgo/scripts/test-tcb.py
run_step "test-identity"    sgo/scripts/test-identity.py
run_step "test-mutations"   sgo/scripts/test-mutations.py
run_step "legacy-audit"     sgo/scripts/legacy-audit.py
run_step "test-negative"    sgo/scripts/test-negative.py
run_step "test-x10"         sgo/scripts/test-x10.py
run_step "test-cli"         sgo/scripts/test-cli.py
run_step "native-lowering"  sgo/scripts/test-native-lowering.py
run_step "map-lowering"     sgo/scripts/test-map-lowering.py
run_step "cross-compile"    bash -c 'cd sgo/testdata/conformance/proc-hello && for t in darwin/arm64 linux/amd64 linux/arm64; do "\$SGO" build -target=\$t -o "/tmp/sgo-gate-\${t%/*}-\${t#*/}" && rm -f "/tmp/sgo-gate-\${t%/*}-\${t#*/}"; done'
run_step "runtime-lane"     sgo/scripts/runtime-lane.sh -count=1 -run 'TestSGo|TestAPI' runtime sgo
if [ "$fast" = 0 ]; then
  run_step "test-tls"       sgo/scripts/test-tls.py
  run_step "test-std-pem"   sgo/scripts/test-std-pem.py --seed 1
  run_step "test-std-crypto" sgo/scripts/test-std-crypto.py --seed 1
  run_step "runtime-race"   sgo/scripts/runtime-lane.sh -race -count=1 -run 'TestSGo' runtime
  run_step "host-trust"     bash -c 'sgo/scripts/test-host-pkg.sh --only "trust.go tcbtable.go trust_test.go" cmd/compile/internal/sgoadmit -count=1 && sgo/scripts/test-host-pkg.sh --only "sgoidcfg.go sgotcb.go sgoidcfg_test.go" cmd/link/internal/ld -count=1'
fi
run_step "clean-tree"       bash -c 'test -z "\$(git status --porcelain --untracked-files=all)"'

echo "=== sgo gate end \$(date -u +%FT%TZ), \$(( (\$(date +%s) - start_ts) / 60 ))m\$(( (\$(date +%s) - start_ts) % 60 ))s, fail=\$fail ==="
if [ "\$fail" = 0 ]; then
  echo "GATE-PASS"
else
  echo "GATE-FAIL"
fi
exit "\$fail"
EOF
}

torn=0
teardown() {
  local rc=$?
  [ "$torn" = 0 ] || return "$rc"
  torn=1
  [ "${keep:-0}" = 0 ] || return "$rc"
  [ -f "$STATE/id" ] || return "$rc"
  if cmd_down >/dev/null 2>&1; then
    echo "ec2.sh: host terminated" >&2
  elif ssh_ "sudo -n shutdown -h now" >/dev/null 2>&1 || ! ssh_ true >/dev/null 2>&1; then
    echo "ec2.sh: AWS API refused down; host $(cat "$STATE/id") shut down from inside" >&2
  else
    echo "ec2.sh: WARNING: could not end host $(cat "$STATE/id") in $(cat "$STATE/region" 2>/dev/null); run ec2.sh sweep --terminate" >&2
  fi
  return "$rc"
}

run_() { "$@" & wait $!; }
on_signal() {
  pkill -TERM -P $$ 2>/dev/null || true
  exit 130
}

cmd_gate() {
  local fast=0 image=0 a sha out tries t ok=0 lost n said script log_file st
  keep=0
  for a in "$@"; do
    case $a in
      --fast) fast=1 ;;
      --image) image=1 ;;
      --keep) keep=1 ;;
      *) die "usage: gate [--fast] [--image] [--keep]" ;;
    esac
  done
  [ -z "$(git -C "$ROOT" status --porcelain)" ] ||
    die "uncommitted changes: gate verifies a commit (commit or stash first)"
  sha=$(git -C "$ROOT" rev-parse HEAD)
  trap teardown EXIT
  trap on_signal INT TERM HUP
  out=$COMMON_ROOT/.work/ec2-runs
  mkdir -p "$out"
  tries=$((${SGO_EC2_RETRIES:-2} + 1))
  export SGO_EC2_AVOID
  SGO_EC2_AVOID=$(mktemp "${TMPDIR:-/tmp}/sgo-ec2-avoid.XXXXXX")
  for t in $(seq 1 "$tries"); do
    ssh_ true 2>/dev/null || run_ cmd_up || { cmd_down >/dev/null 2>&1 || true; continue; }
    if run_ cmd_deploy --committed; then
      script=$(mktemp "${TMPDIR:-/tmp}/sgo-gate-script.XXXXXX")
      write_gate_script "$fast" "${SGO_EC2_GRACE_MIN:-20}" >"$script"
      scp -q -i "$KEY" -o UserKnownHostsFile="$STATE/known_hosts" "$script" "$(host):gate.sh"
      rm -f "$script"
      ssh_ "tmux kill-session -t sgo 2>/dev/null || true; tmux new-session -d -s sgo \
        'cd ~/sgolang && bash ~/gate.sh > ~/$LOG 2>&1; echo run-done >> ~/$LOG'"
      echo "gate running on $(cat "$STATE/ip") for ${sha:0:10} (try $t of $tries) ..."
      n=0
      while run_ sleep 15; do
        if said=$(ssh_ "grep -c '^run-done$' ~/$LOG 2>/dev/null || echo 0; tmux has-session -t sgo 2>/dev/null && echo alive || echo dead" 2>/dev/null); then
          n=0
          if [ "$(echo "$said" | head -n 1)" -ge 1 ] 2>/dev/null; then
            ok=1
            break
          fi
          if [ "$(echo "$said" | tail -n 1)" = dead ]; then
            echo "ec2.sh: gate session ended without run-done" >&2
            ok=1
            break
          fi
        else
          n=$((n + 1))
          if [ -f "$STATE/id" ]; then
            st=$(aws_ ec2 describe-instances --instance-ids "$(cat "$STATE/id")" \
              --query 'Reservations[0].Instances[0].State.Name' 2>/dev/null || true)
            case $st in
              shutting-down | terminated | stopping | stopped)
                echo "ec2.sh: instance $(cat "$STATE/id") is $st" >&2
                break
                ;;
            esac
          fi
          [ "$n" -lt 12 ] || break
        fi
      done
      [ "$ok" = 1 ] && break
    fi
    lost=$(cat "$STATE/placement" 2>/dev/null || true)
    [ -z "$lost" ] || echo "$lost" >>"$SGO_EC2_AVOID"
    echo "ec2.sh: host lost (try $t of $tries; ${lost:-placement unknown} avoided); retrying" >&2
    cmd_down >/dev/null 2>&1 || true
  done
  rm -f "$SGO_EC2_AVOID"
  [ "$ok" = 1 ] || die "gate did not finish after $tries try(ies)"

  log_file="$out/${sha:0:10}.log"
  scp -q -i "$KEY" -o UserKnownHostsFile="$STATE/known_hosts" "$(host):$LOG" "$log_file"
  if [ "$image" = 1 ]; then
    cmd_image
  fi
  if grep -q '^GATE-PASS$' "$log_file"; then
    echo "PASS ${sha:0:10} (log: $log_file)"
  else
    echo "FAIL ${sha:0:10} (log: $log_file)" >&2
    grep '^FAIL ' "$log_file" >&2 || tail -n 40 "$log_file" >&2
    exit 1
  fi
}

cmd_image() {
  local keep_old=0 id rev ami name st other
  [ "${1:-}" = --keep ] && keep_old=1
  [ -f "$STATE/id" ] || die "no host (run: up)"
  id=$(cat "$STATE/id")
  rev=$(ssh_ 'git -C ~/sgolang rev-parse --short HEAD 2>/dev/null || echo none')
  # Clean transient logs and build scratch while keeping ~/sgolang, ~/.cache/sgolang (bootstrap + runtime-lane), and pkg/tool.
  ssh_ "rm -f ~/gate.sh ~/$LOG ~/head.bundle; sync"
  name="$NAME-$(date -u +%Y%m%d-%H%M%S)-$rev"
  ami=$(aws_ ec2 create-image --instance-id "$id" --name "$name" --no-reboot \
    --description "$NAME warm host: repo, go bootstrap, stage0, runtime-lane ($rev)" \
    --tag-specifications "ResourceType=image,Tags=[{Key=project,Value=$NAME}]" \
    "ResourceType=snapshot,Tags=[{Key=project,Value=$NAME}]" --query ImageId)
  echo "creating $ami ($name) ..."
  while :; do
    st=$(aws_ ec2 describe-images --image-ids "$ami" --query 'Images[0].State')
    case $st in
      available) break ;;
      failed | invalid | error | deregistered) die "image $ami: $st" ;;
    esac
    sleep 15
  done
  echo "$ami" >"$SHARED/image-$REGION"
  echo "$ami available; up in $REGION boots from it"
  if [ "$keep_old" = 0 ]; then
    for other in $(aws_ ec2 describe-images --owners self \
      --filters "Name=tag:project,Values=$NAME" Name=state,Values=available \
      --query 'Images[].ImageId'); do
      [ "$other" = "$ami" ] || delete_image "$other" ||
        echo "could not retire $other (run cleanup)" >&2
    done
  fi
}

delete_image() {
  local r=${2:-$REGION} snaps s
  snaps=$(aws --region "$r" --output text ec2 describe-images --image-ids "$1" \
    --query 'Images[0].BlockDeviceMappings[].Ebs.SnapshotId' 2>/dev/null || true)
  aws --region "$r" ec2 deregister-image --image-id "$1" && echo "  deregistered $1"
  for s in $snaps; do
    if [ "$s" != None ]; then
      aws --region "$r" ec2 delete-snapshot --snapshot-id "$s" && echo "  deleted $s"
    fi
  done
}

cmd_cleanup() {
  local all=0 dry=0 only="" r cur imgs ami kept used snap size n
  while [ $# -gt 0 ]; do
    case $1 in
      --all) all=1 ;;
      --dry-run) dry=1 ;;
      --region) only=${2:-}; [ -n "$only" ] || die "usage: cleanup [--all] [--dry-run] [--region <r>]"; shift ;;
      *) die "usage: cleanup [--all] [--dry-run] [--region <r>]" ;;
    esac
    shift
  done
  for r in ${only:-$(printf '%s\n' $REGIONS $(ls "$SHARED" 2>/dev/null | sed -n 's/^image-//p') | sort -u)}; do
    echo "== $r"
    cur=$(cat "$SHARED/image-$r" 2>/dev/null || true)
    imgs=$(aws --region "$r" --output text ec2 describe-images --owners self \
      --filters "Name=tag:project,Values=$NAME" --query 'Images[].ImageId' | tr '\t' ' ')
    kept=""
    for ami in $imgs; do
      if [ "$ami" = "$cur" ] && [ $all = 0 ]; then
        kept=$ami
        echo "  keep $ami (current)"
      elif [ $dry = 1 ]; then
        echo "  would delete image $ami"
      else
        delete_image "$ami" "$r"
      fi
    done
    if [ -n "$cur" ] && [ -z "$kept" ]; then
      echo "  state: forget $cur"
      [ $dry = 1 ] || rm -f "$SHARED/image-$r"
    fi
    used=""
    if [ -n "$kept" ]; then
      used=$(aws --region "$r" --output text ec2 describe-images --image-ids "$kept" \
        --query 'Images[0].BlockDeviceMappings[].Ebs.SnapshotId')
    fi
    aws --region "$r" --output text ec2 describe-snapshots --owner-ids self \
      --filters "Name=tag:project,Values=$NAME" --query 'Snapshots[].[SnapshotId,VolumeSize]' |
      while read -r snap size; do
        [ -n "$snap" ] || continue
        if echo " $used " | tr '\t' ' ' | grep -q " $snap "; then
          echo "  keep $snap (${size} GB, current image)"
        elif [ $dry = 1 ]; then
          echo "  would delete snapshot $snap (${size} GB)"
        else
          aws --region "$r" ec2 delete-snapshot --snapshot-id "$snap" && echo "  deleted $snap (${size} GB)"
        fi
      done
    n=$(aws --region "$r" --output text ec2 describe-instances \
      --filters "Name=tag:project,Values=$NAME" Name=instance-state-name,Values=pending,running \
      --query 'length(Reservations[].Instances[])')
    [ "${n:-0}" = 0 ] || echo "  WARNING: $n instance(s) running here (inspect: SGO_EC2_REGION=$r sgo/scripts/ec2.sh list)"
  done
}

cmd_images() {
  aws_ ec2 describe-images --owners self --filters "Name=tag:project,Values=$NAME" \
    --query 'Images[].[ImageId,Name,State,CreationDate]'
  echo "up in $REGION boots from: $(cat "$SHARED/image-$REGION" 2>/dev/null || echo 'Ubuntu 24.04 (no image)')"
}

cmd_down() {
  local all=0 force=0 a ids="" other=""
  for a in "$@"; do
    case $a in
      --all) all=1 ;;
      --force) force=1 ;;
      *) die "usage: down [--all [--force]]" ;;
    esac
  done
  if [ $all = 1 ]; then
    local rows id own br st
    rows=$(aws_ ec2 describe-instances \
      --filters "Name=tag:project,Values=$NAME" Name=instance-state-name,Values=pending,running,stopping,stopped \
      --query "Reservations[].Instances[].[InstanceId,Tags[?Key=='owner']|[0].Value,Tags[?Key=='branch']|[0].Value,State.Name]")
    while IFS=$'\t' read -r id own br st; do
      [ -n "$id" ] || continue
      [ "$own" = None ] && own=""
      [ "$br" = None ] && br=""
      if [ $force = 1 ] || [ "$own" = "$OWNER" ]; then
        ids="$ids $id"
      else
        other="${other}  $id (owner=${own:-unknown}, branch=${br:-unknown}, state=$st)\n"
      fi
    done <<<"$rows"
    if [ -n "$other" ]; then
      printf "ec2.sh: refusing to terminate other slots' instances in %s:\n%b" "$REGION" "$other" >&2
      die "pass --all --force to terminate every slot's instances, or use 'down' for slot '$OWNER' alone"
    fi
  else
    [ -f "$STATE/id" ] || die "no host recorded for slot '$OWNER' (inspect: sgo/scripts/ec2.sh list)"
    ids=$(cat "$STATE/id")
  fi
  ids=$(echo "$ids" | xargs)
  [ -n "$ids" ] || { echo "nothing to terminate for slot '$OWNER'"; return; }
  # shellcheck disable=SC2086
  aws_ ec2 terminate-instances --instance-ids $ids --query 'TerminatingInstances[].[InstanceId,CurrentState.Name]'
  rm -f "$STATE/id" "$STATE/ip" "$STATE/known_hosts" "$STATE/region" "$STATE/placement"
}

cmd_list() {
  local mine="" rows id typ st own br ts ip
  [ -f "$STATE/id" ] && mine=$(cat "$STATE/id")
  rows=$(aws_ ec2 describe-instances --filters "Name=tag:project,Values=$NAME" \
    --query "Reservations[].Instances[].[InstanceId,InstanceType,State.Name,Tags[?Key=='owner']|[0].Value,Tags[?Key=='branch']|[0].Value,LaunchTime,PublicIpAddress]")
  while IFS=$'\t' read -r id typ st own br ts ip; do
    [ -n "$id" ] || continue
    [ -z "$own" ] || [ "$own" = None ] && own="-"
    [ -z "$br" ] || [ "$br" = None ] && br="-"
    [ -z "$ip" ] || [ "$ip" = None ] && ip="-"
    printf "%-20s %-13s %-13s %-16s %-20s %-26s %s%s\n" \
      "$id" "$typ" "$st" "$own" "$br" "$ts" "$ip" \
      "$([ "$id" = "$mine" ] && echo "  <- $OWNER" || true)"
  done <<<"$rows"
}

cmd_sweep() {
  local term=0 r rows id typ st ts found=0
  [ "${1:-}" = --terminate ] && term=1
  for r in $REGIONS; do
    rows=$(aws --cli-connect-timeout 5 --region "$r" --output text ec2 describe-instances \
      --filters "Name=tag:project,Values=$NAME" \
      Name=instance-state-name,Values=pending,running,stopping,stopped \
      --query 'Reservations[].Instances[].[InstanceId,InstanceType,State.Name,LaunchTime]') ||
      die "cannot describe instances in $r"
    while IFS=$'\t' read -r id typ st ts; do
      [ -n "$id" ] || continue
      found=1
      printf "%-14s %-20s %-13s %-12s %s\n" "$r" "$id" "$typ" "$st" "$ts"
      if [ "$term" = 1 ]; then
        aws --region "$r" --output text ec2 terminate-instances --instance-ids "$id" \
          --query 'TerminatingInstances[].[InstanceId,CurrentState.Name]'
      fi
    done <<<"$rows"
  done
  if [ "$found" = 0 ]; then
    echo "sweep: no $NAME instances across: $REGIONS"
  elif [ "$term" = 0 ]; then
    return 1
  fi
}

case "${1:-}" in
  price) shift; cmd_price "$@" ;;
  prices) cmd_prices ;;
  best) shift; cmd_best "$@" ;;
  pin) shift; cmd_pin "$@" ;;
  unpin) rm -f "$SHARED/pinned-region"; echo "unpinned (default us-east-2)" ;;
  up) shift; cmd_up "$@" ;;
  deploy) shift; cmd_deploy "$@" ;;
  exec) shift; cmd_exec "$@" ;;
  run) shift; cmd_run "$@" ;;
  log) ssh_ "tail -n 50 -f ~/$LOG" ;;
  ssh) shift; if [ $# -eq 0 ]; then ssh_ -t; else ssh_ "$@"; fi ;;
  gate) shift; cmd_gate "$@" ;;
  image) shift; cmd_image "$@" ;;
  images) cmd_images ;;
  cleanup) shift; cmd_cleanup "$@" ;;
  list) cmd_list ;;
  down) shift; cmd_down "$@" ;;
  sweep) shift; cmd_sweep "$@" ;;
  *) sed -n '6,/^set -euo/p' "$HERE/ec2.sh" | sed '$d'; exit 2 ;;
esac
