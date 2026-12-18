#!/usr/bin/env python3
# TODO: Implement a host-aware Iluvatar worker config generator and validator.
#
# Modes:
# 1. Initial generation for a fresh machine:
#    - Detect CPU and memory capacity and available network interfaces.
#    - Suggest host-specific worker settings such as CPU/memory limits,
#      hardware_interface, and a non-conflicting bridge name.
#    - Preserve headroom for the OS and worker; do not silently choose
#      experiment-specific settings such as scheduling policy or domain count.
#    - Show a proposed config/diff for review before writing it.
#
# 2. Validation of an existing run config:
#    - Validate recognized worker config keys, types, enum values, and ranges.
#    - Check host-dependent values against detected machine facts.
#    - Validate the merged base config, experiment config, and --set overrides.
#    - Report warnings separately from errors and never rewrite the input file.
#
# Design notes:
# - Keep host-specific base config separate from experiment overlays.
# - Use the worker's config types/defaults as the source for valid options;
#   tie generated schema/default information to the worker revision.
# - Treat detected values as suggestions when hardware/network intent is
#   ambiguous. In particular, the CNI bridge name is a virtual identifier,
#   while hardware_interface must name a usable host interface.
