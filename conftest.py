import os

# No protector is selected by default: several exist (HybridKemProtector,
# WibuModelProtection) and none runs without setup, so with more than one present
# the loader refuses to pick one. The suite therefore runs with protection
# disabled; the protector-specific tests enable and select one explicitly.
os.environ.setdefault("SMILE_PROTECTOR_ENABLED", "false")
