"""The stage chain. Each stage takes typed input, returns typed output, and may end the
chain with a recorded reason. Calls core.analysis and core.safety; never calls the UI.

Owner: Adil.
"""
