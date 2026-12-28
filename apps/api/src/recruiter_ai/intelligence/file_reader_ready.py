"""Imported last by the process that `file_reader` copies for each file, and nowhere else.

It sets everything loaded so far aside from Python's memory sweep. Without this,
every copy swept all of it again: a third of the work of reading a PDF.
"""

import gc

gc.collect()
gc.freeze()
