"""pytest bootstrap: keep the test-suite deterministic (no background threads, no external services)."""
import os

# gRPC milestones run the agent synchronously under test; production default is "background".
os.environ.setdefault("GRPC_AGENT_MODE", "inline")
