from core_logic import WatchCore, DummyNotifier

sink = []
notifier = DummyNotifier(sink)
core = WatchCore(notifier, epsilon_pct=0.1, poll_seconds=5, confirm_seconds=10)

bal = 50000.0
def step(eq):
    core.process_sample(bal, eq)

print("--- START SIM ---")
step(50000.0); step(50000.0)    # idle
step(49940.0); step(49940.0)    # enter trade (after 10s)
step(49870.0)                   # add position (delta -70)
# emulate partial close: realized +120, still -55 floating
core.last_balance -= 120.0
step(49945.0)
step(50000.0); step(50000.0)    # exit (after 10s)
print("--- EVENTS ---")
for line in sink:
    print(line)
print("--- END SIM ---")
