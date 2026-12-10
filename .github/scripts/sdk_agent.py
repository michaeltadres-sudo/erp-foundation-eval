"""D-076 agent: runs a task with the Claude Agent SDK on an API key (test branches only)."""
import asyncio, os, sys
from claude_agent_sdk import query, ClaudeAgentOptions, ResultMessage, AssistantMessage, TextBlock

async def main():
    prompt = open(sys.argv[1], encoding="utf-8").read()
    opts = ClaudeAgentOptions(
        model=os.environ.get("AGENT_MODEL", "claude-sonnet-5-5"),
        max_turns=int(os.environ.get("MAX_TURNS", "60")),
        allowed_tools=["Bash", "Read", "Edit", "Write", "Glob", "Grep"],
        permission_mode="bypassPermissions",
        cwd=os.getcwd(),
    )
    rc = 1
    async for m in query(prompt=prompt, options=opts):
        if isinstance(m, AssistantMessage):
            for b in m.content:
                if isinstance(b, TextBlock):
                    print("AGENT:", b.text[:2000], flush=True)
        elif isinstance(m, ResultMessage):
            print(f"RESULT is_error={m.is_error} turns={m.num_turns} cost_usd={m.total_cost_usd}", flush=True)
            rc = 1 if m.is_error else 0
    sys.exit(rc)

asyncio.run(main())
