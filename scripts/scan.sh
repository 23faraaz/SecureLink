#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."

scan_directory=$(mktemp -d)
trap 'rm -f -- "$scan_directory"/{api,worker,dashboard}.tar; rmdir -- "$scan_directory"' EXIT
for service in api worker dashboard; do
    container=$(docker compose "$@" ps -q "$service")
    if [[ -z $container ]]; then
        printf 'Start %s with Compose before scanning its running image.\n' "$service" >&2
        exit 1
    fi
    image=$(docker inspect --format '{{.Image}}' "$container")
    docker image save "$image" > "$scan_directory/$service.tar"
done

scan_mount=$scan_directory
if command -v cygpath >/dev/null 2>&1; then
    scan_mount=$(cygpath -w "$scan_directory")
fi
# Scan the archives together so they use the same vulnerability database.
MSYS_NO_PATHCONV=1 docker run --rm \
    --mount "type=bind,source=$scan_mount,target=/scan,readonly" \
    --entrypoint /bin/sh "${TRIVY_IMAGE:-aquasec/trivy:0.76.2}" -ec '
    for service in api worker dashboard; do
        printf "\n=== %s ===\n" "$service"
        trivy image --no-progress --scanners vuln,secret --input "/scan/$service.tar"
    done
'
