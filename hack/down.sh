#!/usr/bin/env bash
source "$(dirname "$0")/lib.sh"
kind delete cluster --name "$CLUSTER"
