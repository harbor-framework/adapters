# Sourced by test.sh, by collect.sh, and by the task's healthcheck, which run as root.
#
# A sandbox gets the NVIDIA driver's libraries, libcuda.so.1 among them, from its provider when
# it starts, after the image was built. On a Docker host the NVIDIA container runtime then
# refreshes the linker cache, and the original benchmark's container gets the libraries'
# directory in LD_LIBRARY_PATH (apptainer --nv). A sandbox whose provider does neither still
# runs CUDA, because the dynamic linker also searches its default directories. But Triton looks
# for libcuda.so.1 in the linker cache and in LD_LIBRARY_PATH only, and torch.compile then stops
# with "libcuda.so cannot found!". vLLM compiles its model when it starts, so its server never
# becomes ready.

# Where the linker cache has libcuda.so.1, or nothing. awk reads the whole list, so that ldconfig
# never writes to a closed pipe, which a caller with pipefail would take for a failure.
cached_libcuda() {
    local -x PATH="/usr/sbin:/sbin:${PATH}"
    ldconfig -p 2> /dev/null | awk '$1 == "libcuda.so.1" && !seen++ { print $NF }'
    return 0
}

# Refresh the linker cache, as the NVIDIA container runtime does, and print where it has
# libcuda.so.1 afterwards. A server that does not look in the cache runs without it, so a
# refresh that fails or finds nothing is reported and does not end the trial.
refresh_linker_cache() {
    local -x PATH="/usr/sbin:/sbin:${PATH}"
    local before after found
    before="$(cached_libcuda)"
    if ! ldconfig; then
        echo "linker cache: ldconfig failed; libcuda.so.1 => ${before:-not listed}"
        return 0
    fi
    after="$(cached_libcuda)"
    if [ -z "${after}" ]; then
        # Without a GPU there is no such library. With one, name the copies that the cache misses.
        found="$(find /lib /usr/lib /usr/lib64 /usr/local/nvidia -maxdepth 3 -name libcuda.so.1 2> /dev/null | tr '\n' ' ')"
        echo "linker cache: libcuda.so.1 is not listed after ldconfig; found: ${found:-none}"
    elif [ "${after}" = "${before}" ]; then
        echo "linker cache: libcuda.so.1 => ${after}"
    else
        echo "linker cache: libcuda.so.1 => ${after} (${before:-not listed} before ldconfig)"
    fi
    return 0
}
