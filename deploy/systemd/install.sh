#!/usr/bin/env bash
set -euo pipefail

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo_dir="$(cd "${script_dir}/../.." && pwd)"
template="${script_dir}/mcp-http.service.template"
unit_name="mcp-http.service"
unit_target="/etc/systemd/system/${unit_name}"
docker_bin="$(command -v docker || true)"

if [[ -z "${docker_bin}" ]]; then
  echo "docker was not found in PATH" >&2
  exit 1
fi

if [[ ! -f "${repo_dir}/docker-compose.yml" ]]; then
  echo "docker-compose.yml was not found under ${repo_dir}" >&2
  exit 1
fi

if [[ ! -f "${repo_dir}/.env" ]]; then
  echo "warning: ${repo_dir}/.env is absent; BRAIN authentication will remain unavailable" >&2
fi

escape_sed() {
  printf '%s' "$1" | sed 's/[&|]/\\&/g'
}

tmp_unit="$(mktemp)"
trap 'rm -f "${tmp_unit}"' EXIT

sed \
  -e "s|@@INSTALL_DIR@@|$(escape_sed "${repo_dir}")|g" \
  -e "s|@@DOCKER_BIN@@|$(escape_sed "${docker_bin}")|g" \
  "${template}" > "${tmp_unit}"

install -m 0644 "${tmp_unit}" "${unit_target}"
systemctl daemon-reload
systemctl enable --now "${unit_name}"
systemctl status "${unit_name}" --no-pager
