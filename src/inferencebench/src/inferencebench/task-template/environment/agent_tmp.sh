# Sourced by test.sh and by the task's healthcheck, which run as root.
#
# The image's environment points the agent's tools at cache directories in /tmp:
# XDG_CACHE_HOME=/tmp/xdg_cache and the others below. The original benchmark mounts a directory
# of the job's own user at /tmp and empties it before the final evaluation (run_task.sh), so the
# agent and its server can always create them. In a sandbox, /tmp comes with the image, and
# whatever ran as root with that environment, in the image's build or while the sandbox was set
# up, can have left one of them behind as root's. User agent cannot write to it then: vLLM, for
# one, stops with "Permission denied" at /tmp/xdg_cache/vllm.

# Make each of those directories empty and user agent's, which is how they start in the
# original. Print what was in the way. The callers run this while user agent has no process:
# before the agent starts, and after test.sh has stopped that user's processes.
reset_cache_dirs() {
    local name dir
    for name in XDG_CACHE_HOME VLLM_TORCH_COMPILE_CACHE_DIR TORCHINDUCTOR_CACHE_DIR \
        TORCH_EXTENSIONS_DIR TRITON_CACHE_DIR CUDA_CACHE_PATH PIP_CACHE_DIR; do
        dir="${!name-}"
        # Only a name directly in /tmp, which root owns and whose sticky bit keeps user agent
        # from replacing what root creates there.
        [[ "${dir}" =~ ^/tmp/[A-Za-z0-9_][A-Za-z0-9._-]*$ ]] || continue
        if [ -e "${dir}" ] || [ -L "${dir}" ]; then
            echo "replacing $(ls -ld -- "${dir}" 2>&1)"
        fi
        # mkdir fails if the path still exists, so chown reaches nothing but the new directory.
        rm -rf -- "${dir}" && mkdir -m 755 -- "${dir}" && chown -h agent:agent -- "${dir}" || return 1
    done
}
