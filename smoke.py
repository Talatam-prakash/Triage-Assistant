from app.config.config_loader import load_config
from app.providers.llm_client import build_client
from app.utils.cost_tracker import CostTracker

config = load_config()
tracker = CostTracker.from_config(config)
client = build_client(config, seed=config["seed"], tracker=tracker,
                      **config["client"])

notes = [
    "Client reported their partner has access to a weapon and recent threats were made.",
    "Routine follow-up call completed. Client doing well, no concerns raised.",
]
for i in range(20):
    r = client.invoke("Triage this case and reply with JSON.", notes[i % 2])
    print(i, r.served_by, "fallback" if r.fallback_used else "",
          f"attempts={r.primary_attempts}", r.response.text[:40] if r.ok else "FAILSAFE")

print(tracker.snapshot())