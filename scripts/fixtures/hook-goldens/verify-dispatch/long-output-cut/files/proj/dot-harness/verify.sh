#!/usr/bin/env bash
for i in $(seq 1 900); do echo "line $i"; echo "err $i" >&2; done; exit 1
