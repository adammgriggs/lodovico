"""Lodovico: optical music recognition for early printed white mensural music.

Copyright (c) 2026 the Lodovico project author. All rights reserved.
Private and unpublished. No licence is granted yet.
"""

__version__ = "0.1.0.dev0"

#: Version of the on-disk project format. Bump when the manifest layout changes.
#: 8 adds scholarly sources (a print or a manuscript), the books inside them,
#: pieces and a working set. Older projects open as one print containing one
#: book, with every page in the working set. The adapted reader, if there is
#: one, stays with that source. The file is rewritten on the next save.
#: 9 stores which recognition profile the project, and each source, uses.
#: Older projects open on the read-only base-mensural profile.
#: 10 stores lyric underlay syllables and their links to notes.
PROJECT_SCHEMA_VERSION = 10
#: Oldest project format this version can open (and upgrade on the next save).
PROJECT_SCHEMA_MIN = 1
