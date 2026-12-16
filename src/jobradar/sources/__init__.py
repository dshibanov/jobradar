from . import himalayas, hn, jobicy, nomads, remoteok, remotive, wwr
from .ats import Board

SOURCES = {
    "himalayas": himalayas,
    "hn": hn,
    "jobicy": jobicy,
    "nomads": nomads,
    "remoteok": remoteok,
    "remotive": remotive,
    "wwr": wwr,
    "greenhouse": Board("greenhouse"),
    "lever": Board("lever"),
    "ashby": Board("ashby"),
}
