"""Module B: the stage chain (Observe, Attribute, Decide, Remediate, Verify).

Each stage takes typed input, returns typed output, and may end the chain with a
recorded reason. It calls core.analysis, core.safety and the agent; it never calls the UI.
"""
