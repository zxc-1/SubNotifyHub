#!/bin/sh
set -eu

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
PATCH_FILE="$SCRIPT_DIR/0001-powerlist-openlist-compat.patch"
. "$SCRIPT_DIR/upstream.env"

SOURCE_REPO=${POWERLIST_SOURCE:-${1:-/Users/dala/Desktop/emby-orbstack/powerlist_compat_src}}

fail() {
  printf 'powerlist compatibility build failed: %s\n' "$1" >&2
  exit 1
}

sha256_file() {
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$1" | awk '{print $1}'
  elif command -v shasum >/dev/null 2>&1; then
    shasum -a 256 "$1" | awk '{print $1}'
  else
    fail 'sha256sum or shasum is required'
  fi
}

for command_name in git docker curl tar awk mktemp; do
  command -v "$command_name" >/dev/null 2>&1 || fail "$command_name is required"
done

[ -d "$SOURCE_REPO/.git" ] || [ -f "$SOURCE_REPO/.git" ] || fail "not a Git checkout: $SOURCE_REPO"
[ -f "$PATCH_FILE" ] || fail "missing compatibility patch: $PATCH_FILE"
[ "$(sha256_file "$PATCH_FILE")" = "$PATCH_SHA256" ] || fail 'compatibility patch checksum mismatch'
[ "$(git -C "$SOURCE_REPO" rev-parse "$UPSTREAM_COMMIT")" = "$UPSTREAM_COMMIT" ] || fail 'pinned upstream commit is unavailable'
[ "$(git -C "$SOURCE_REPO" rev-parse "$COMPAT_COMMIT")" = "$COMPAT_COMMIT" ] || fail 'audited compatibility commit is unavailable'
[ "$(git -C "$SOURCE_REPO" merge-base "$UPSTREAM_COMMIT" "$COMPAT_COMMIT")" = "$UPSTREAM_COMMIT" ] || fail 'compatibility history has the wrong upstream base'
[ -z "$(git -C "$SOURCE_REPO" status --short)" ] || fail 'PowerList source checkout is not clean'

WORK_ROOT=$(mktemp -d "${TMPDIR:-/tmp}/powerlist-compat-build.XXXXXX")
SOURCE_WORKTREE="$WORK_ROOT/source"
OUTPUT_DIR="$WORK_ROOT/output"
TEST_LOG="$WORK_ROOT/go-test.log"
BUILD_LOG="$WORK_ROOT/go-build.log"
FRONTEND_ARCHIVE="$WORK_ROOT/frontend.tar.gz"

cleanup() {
  if [ -d "$SOURCE_WORKTREE" ]; then
    git -C "$SOURCE_REPO" worktree remove --force "$SOURCE_WORKTREE" >/dev/null 2>&1 || true
  fi
  rm -rf "$WORK_ROOT"
}
trap cleanup EXIT HUP INT TERM

git -C "$SOURCE_REPO" worktree add --detach "$SOURCE_WORKTREE" "$UPSTREAM_COMMIT" >/dev/null 2>&1
git -C "$SOURCE_WORKTREE" apply --unidiff-zero --index "$PATCH_FILE"

APPLIED_TREE=$(git -C "$SOURCE_WORKTREE" write-tree)
AUDITED_TREE=$(git -C "$SOURCE_REPO" rev-parse "$COMPAT_COMMIT^{tree}")
[ "$APPLIED_TREE" = "$AUDITED_TREE" ] || fail 'applied patch tree differs from the audited compatibility tree'

curl -fsSL --retry 3 --connect-timeout 15 "$FRONTEND_URL" -o "$FRONTEND_ARCHIVE"
[ "$(sha256_file "$FRONTEND_ARCHIVE")" = "$FRONTEND_SHA256" ] || fail 'frontend archive checksum mismatch'
mkdir -p "$SOURCE_WORKTREE/public/dist" "$OUTPUT_DIR"
tar -xzf "$FRONTEND_ARCHIVE" -C "$SOURCE_WORKTREE/public/dist"
[ -f "$SOURCE_WORKTREE/public/dist/index.html" ] || fail 'frontend archive does not contain index.html'

if ! docker run --rm \
  -e GOFLAGS=-mod=readonly \
  -e GOPROXY=https://goproxy.cn,direct \
  -v "$SOURCE_WORKTREE:/src:ro" \
  -v powerlist_compat_go_mod:/go/pkg/mod \
  -v powerlist_compat_go_build:/root/.cache/go-build \
  -w /src \
  "$GO_IMAGE" \
  go test ./internal/db ./drivers/aliyundrive_open ./drivers/baidu_netdisk -count=1 >"$TEST_LOG" 2>&1; then
  cat "$TEST_LOG" >&2
  fail 'target package tests failed'
fi

UPSTREAM_SHORT=$(printf '%s' "$UPSTREAM_COMMIT" | cut -c1-7)
COMPAT_SHORT=$(printf '%s' "$COMPAT_COMMIT" | cut -c1-7)
COMMIT_METADATA="$UPSTREAM_SHORT+$COMPAT_SHORT"
LDFLAGS="-w -s -X 'github.com/OpenListTeam/OpenList/v4/internal/conf.BuiltAt=$BUILD_AT' -X 'github.com/OpenListTeam/OpenList/v4/internal/conf.GitAuthor=$BUILD_AUTHOR' -X 'github.com/OpenListTeam/OpenList/v4/internal/conf.GitCommit=$COMMIT_METADATA' -X 'github.com/OpenListTeam/OpenList/v4/internal/conf.Version=$BUILD_VERSION' -X 'github.com/OpenListTeam/OpenList/v4/internal/conf.WebVersion=$FRONTEND_VERSION'"

if ! docker run --rm \
  -e GOFLAGS=-mod=readonly \
  -e GOPROXY=https://goproxy.cn,direct \
  -e CGO_ENABLED=0 \
  -v "$SOURCE_WORKTREE:/src:ro" \
  -v "$OUTPUT_DIR:/out" \
  -v powerlist_compat_go_mod:/go/pkg/mod \
  -v powerlist_compat_go_build:/root/.cache/go-build \
  -w /src \
  "$GO_IMAGE" \
  go build -trimpath -tags=jsoniter -ldflags "$LDFLAGS" -o /out/alist . >"$BUILD_LOG" 2>&1; then
  cat "$BUILD_LOG" >&2
  fail 'PowerList binary build failed'
fi

cat >"$WORK_ROOT/Dockerfile" <<EOF
FROM $RUNTIME_IMAGE
COPY --chown=alist:alist --chmod=755 output/alist /opt/alist/alist
LABEL org.opencontainers.image.revision="$COMPAT_COMMIT" \\
      org.opencontainers.image.base.revision="$UPSTREAM_COMMIT" \\
      org.opencontainers.image.version="addd657-v1" \\
      io.subnotifyhub.powerlist.patch-sha256="$PATCH_SHA256"
EOF

cat >"$WORK_ROOT/.dockerignore" <<'EOF'
*
!Dockerfile
!output/
!output/alist
EOF

docker build --quiet --tag "$LOCAL_IMAGE" --file "$WORK_ROOT/Dockerfile" "$WORK_ROOT" >/dev/null
IMAGE_ID=$(docker image inspect "$LOCAL_IMAGE" --format '{{.Id}}')
VERSION_OUTPUT=$(docker run --rm "$LOCAL_IMAGE" version)

printf '%s\n' "$VERSION_OUTPUT" | grep -F "Go Version: go1.26.4 " >/dev/null || fail 'built image uses an unexpected Go version'
printf '%s\n' "$VERSION_OUTPUT" | grep -F "Commit ID: $COMMIT_METADATA" >/dev/null || fail 'built image has unexpected commit metadata'

printf 'tag=%s\nimage_id=%s\n%s\n' "$LOCAL_IMAGE" "$IMAGE_ID" "$VERSION_OUTPUT"
