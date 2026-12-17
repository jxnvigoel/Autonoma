# Re-read guard (internal)

A file read twice without change gets a short 'unchanged, already shown' answer and a 'write now' nudge; whole-file reads written as line ranges count as whole reads. Stops runs that ended with nothing written.
