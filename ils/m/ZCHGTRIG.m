ZCHGTRIG ; meshgraph ils change-log trigger (Phase 1; drafts 7.2/7.3)
 ; Contract: appends ^zchg(seq)="<family>,<node-id>,<action>,<asof>" and
 ; $INCREMENTs ^zchgSeq. The sync daemon (ils/sync/daemon.py) parses the
 ; record with a 3-comma maxsplit, so the asof field may itself contain
 ; commas ($HOROLOG does).
 ; Runs in trigger context: YottaDB NEWs all locals and binds the named
 ; subscript locals (family,id for ^entity lines; id for ^mesh lines;
 ; work for ^meshEdge lines)
 ; declared in ils/m/zchgtrig.trg. $ZTRIGGEROP yields S / K / ZK.
 ; MUST NOT trap errors: on error the implicit BATCH transaction wraps the
 ; triggering update, so the WRITE itself fails (drafts 7.2 fail-closed).
 ; Never SET $ZTVALUE here (that would rewrite the triggering write).
ENT ; ^entity trigger lines: family,id bound (absent on shallower shapes)
 SET fam=$GET(family)
 DO REC
 QUIT
MESH ; ^mesh trigger lines: id bound; the family IS the global
 SET fam="mesh"
 DO REC
 QUIT
MED ; ^meshEdge trigger lines: work bound (the first subscript is a
 ; work id or a serial key); the family IS the global name. The daemon
 ; reconciles ALL of that node's edges from ^meshEdge truth (catalog
 ; projection slice).
 SET fam="meshEdge",id=$GET(work)
 DO REC
 QUIT
REC SET seq=$INCREMENT(^zchgSeq)
 SET ^zchg(seq)=fam_","_$GET(id)_","_$ZTRIGGEROP_","_$HOROLOG
 QUIT
