"""Allow only known installation stages onto the host console."""
import re

PHASE = r"(?:seed-mount|offline-apt-index|offline-apt-packages|network-lockdown|install-agent|start-serial-agent|agent-started|init|ws-(?:cloud-init|media|agent|storage|network|apt|desktop|input|claude|session|ready))"
STAGE = re.compile(r"CVMBOOT (?:stage=)?(" + PHASE + "|FAILED-" + PHASE + r"-line-\d{1,4}-rc-\d{1,3})")
