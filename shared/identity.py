from hashlib import sha256

from agent_core import current_session


def owner(session=None):
    return sha256((session or current_session()).owner.encode()).hexdigest()[:32]
