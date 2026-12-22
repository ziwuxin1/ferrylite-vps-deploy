#!/usr/bin/env bash
# A disposable Debian guest keeps the CI runner's kernel, ports and systemd untouched.
set -euo pipefail
[[ ${GITHUB_ACTIONS:-} == true && ${RUNNER_ENVIRONMENT:-} == github-hosted ]] || exit 2
sudo apt-get update -qq
sudo apt-get install -y --no-install-recommends qemu-system-x86 qemu-utils cloud-image-utils genisoimage acl >/dev/null
umask 077
vm=$(mktemp -d "$RUNNER_TEMP/ferry-guest.XXXXXXXX")
git archive --format=tar HEAD > "$vm/code.tar"
cd "$vm"
image=debian-13-genericcloud-amd64.qcow2
base=https://cloud.debian.org/images/cloud/trixie/latest
for file in SHA512SUMS "$image"; do
  curl -qfsSL --proto '=https' --retry 3 --retry-connrefused --max-time 200 "$base/$file" -o "$file"
done
awk -v name="$image" '$2 == name {print}' SHA512SUMS | sha512sum -c -
qemu-img resize "$image" 6G
ssh-keygen -q -t ed25519 -N '' -f ci
printf '#cloud-config\nssh_authorized_keys:\n  - %s\n' "$(cat ci.pub)" >user-data
printf 'instance-id: ferry-test\nlocal-hostname: ferry-test\n' >meta-data
cloud-localds seed.img user-data meta-data
accel=(-accel tcg -cpu max)
if [[ -c /dev/kvm ]]; then
  sudo setfacl -m "u:$(id -un):rw" /dev/kvm
  accel=(-accel kvm -cpu host)
fi
qemu-system-x86_64 "${accel[@]}" -m 2048 -smp 2 -display none -serial file:console.log \
  -drive "file=$image,if=virtio,format=qcow2" -drive file=seed.img,if=virtio,format=raw \
  -netdev user,id=net0,hostfwd=tcp:127.0.0.1:2222-:22 -device virtio-net-pci,netdev=net0,romfile= \
  -device virtio-rng-pci &
pid=$!
cleanup() {
  kill "$pid" 2>/dev/null || :
  wait "$pid" 2>/dev/null || :
  rm -f ci ci.pub user-data seed.img "$image"
}
trap cleanup EXIT
guest() {
  ssh -o BatchMode=yes -o IdentitiesOnly=yes -o StrictHostKeyChecking=accept-new \
    -o UserKnownHostsFile="$vm/known_hosts" -o ConnectTimeout=4 -p 2222 -i ci debian@127.0.0.1 "$@"
}
wait_for_boot() {
  local previous=${1:-} current
  for _ in {1..70}; do
    kill -0 "$pid"
    if current=$(guest 'test -f /var/lib/cloud/instance/boot-finished && cat /proc/sys/kernel/random/boot_id' 2>/dev/null) &&
       [[ $current =~ ^[0-9a-f-]{36}$ && $current != "$previous" ]]; then
      boot_id=$current
      echo "Debian guest boot_id: $boot_id"
      return 0
    fi
    sleep 3
  done
  echo 'Timed out waiting for a new Debian guest boot' >&2
  return 1
}
wait_for_boot
guest 'set -e; sudo mkdir -m 0700 /root/fixture; sudo tar -xf - -C /root/fixture' < code.tar
guest 'sudo env GITHUB_ACTIONS=true bash -c "cd /root/fixture && bash tests/debian-guest.sh"'
wait_for_boot "$boot_id"
guest 'sudo env GITHUB_ACTIONS=true bash -c "cd /root/fixture && bash tests/debian-guest.sh --after-reboot"'
