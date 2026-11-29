ZCHGTRB ; deliberately broken trigger routine - NEGATIVE TEST FIXTURE ONLY
 ; Referenced only by the broken trigger that test_zchgtrig.py installs
 ; (destructive-marked, scratch-gated). 1/0 raises DIVZERO inside trigger
 ; context; the implicit transaction rolls back and the triggering WRITE
 ; fails with the node absent and ^zchgSeq unchanged (drafts 7.2).
 ; No production trigger definition may ever point at this routine.
 SET broken=1/0
 QUIT
