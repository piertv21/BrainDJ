"""Runs before any test module imports braindj: every path under LOCALAPPDATA (BrainDJ's session, profiles and log,
VirtualDJ's files) points to a throwaway folder, so no test, and no timer a test leaves running, can touch real data."""
import os
import tempfile

os.environ["LOCALAPPDATA"] = tempfile.mkdtemp(prefix="braindj-tests-")
