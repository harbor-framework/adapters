FROM {image}

WORKDIR /testbed

COPY problem_assets/ /testbed/problem_assets/

COPY snapshot-and-collect.sh /usr/local/libexec/harbor-snapshot-and-collect.sh
RUN bash /usr/local/libexec/harbor-snapshot-and-collect.sh freeze /testbed /usr/local/share/harbor-image-baseline {base_commit}
