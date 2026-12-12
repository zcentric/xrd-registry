# aws/aws-emulator has no published image; this follows the documented Docker setup
# (https://docs.aws.amazon.com/emulator/latest/userguide/getting-started-docker.html).
FROM public.ecr.aws/amazonlinux/amazonlinux:2023-minimal
ARG TARGETARCH
RUN ARCH=$([ "$TARGETARCH" = "arm64" ] && echo aarch64 || echo x86_64) && \
    curl -fsSL -o /tmp/aws-emulator.rpm \
      "https://downloads.aws.com/aws-emulator/packages/aws-emulator/LTS/latest/aws-emulator-${ARCH}.rpm" && \
    rpm -i /tmp/aws-emulator.rpm && rm /tmp/aws-emulator.rpm && \
    mkdir -p /home/emulator && chown 1000 /home/emulator
USER 1000
ENV HOME=/home/emulator EMULATOR_BIND_ADDRESS=0.0.0.0 EMULATOR_TELEMETRY=off
ENTRYPOINT ["aws-emulator"]
CMD ["-p", "9297"]
