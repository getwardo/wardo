"""Ce que l'utilisateur pilote directement : commandes (« /suivis »), boutons (prefixe de la donnee « xx:<n> ») et
textes interceptes (adresses de retour des autorisations : jamais envoyees au modele). Chaque feature declare les
siens ; un canal (Telegram : channels/telegram/router.py) ne fait que router. L'aide (/aide) est propre au canal.

Ordre des interceptions = ordre de l'ancien code (banque, puis Google). Les extensions (extensions.py) ajoutent
les leurs apres celles du coeur."""
from collections.abc import Callable

from .. import extensions
from ..channels.base import Button, Command, Intercept, Photo, Reply
from . import (
               actions,
               agenda,
               bank_setup,
               banking,
               connect,
               drive,
               facts,
               followups,
               history,
               profile,
               reminders,
               review,
               todos,
               usage,
               voice_access,
               where,
)
from .conversation import deep

COMMANDS: tuple[Command, ...] = (  # order of the bot's menu: the voice call first
    *voice_access.COMMANDS, *followups.COMMANDS, *todos.COMMANDS, *review.COMMANDS, *facts.COMMANDS, *agenda.COMMANDS, *banking.COMMANDS,
    *where.COMMANDS, *reminders.COMMANDS, *usage.COMMANDS, *history.COMMANDS, *connect.COMMANDS,
    *profile.COMMANDS,
    *extensions.collect("commands"),
)
BUTTONS: tuple[Button, ...] = (
    *followups.BUTTONS, *deep.BUTTONS, *actions.BUTTONS, *agenda.BUTTONS, *drive.BUTTONS, *banking.BUTTONS,
    *where.BUTTONS, *reminders.BUTTONS, *facts.BUTTONS, *todos.BUTTONS, *history.BUTTONS, *connect.BUTTONS, *bank_setup.BUTTONS,
    *profile.BUTTONS,
    *extensions.collect("buttons"),
)
INTERCEPTS: tuple[Intercept, ...] = (*banking.INTERCEPTS, agenda.INTERCEPT, *bank_setup.INTERCEPTS,
                                     *extensions.collect("intercepts"))
# reponses a un message qui porte un objet declare par une extension, photo (la premiere extension qui en traite)
REPLIES: tuple[Reply, ...] = extensions.collect("replies")
# files received (bytes, file name) -> handled? First one that takes it. Google client (JSON downloaded from Google)
DOCUMENTS: tuple[Callable[[bytes, str], bool], ...] = (lambda raw, name: name.lower().endswith(".json")
                                                        and agenda.receive_client_file(raw),)
PHOTO: Photo | None = next((e.photo for e in extensions.loaded() if e.photo), None)
# lignes d'aide ajoutees par les extensions (/aide)
HELP: str = "\n".join(e.help for e in extensions.loaded() if e.help)
