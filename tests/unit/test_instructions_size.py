"""Claude Code truncates server instructions at 4096 characters (seen in its MCP log: 5526 -> 4096): the rules at
the end were lost. Keep them under the limit with a margin."""
from kompas_mcp.server import INSTRUCTIONS


def test_instructions_fit_the_client_limit():
    # 26.11.2026: 3800 -> 3850 for the receipt / Ctrl+Z rule moved here from 21 tool descriptions
    assert len(INSTRUCTIONS) <= 3850, len(INSTRUCTIONS)
