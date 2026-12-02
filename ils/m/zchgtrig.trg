; meshgraph ils change-log triggers (Phase 1; drafts 7.2/7.3)
; Loaded by install_zchgtrig.sh via `mupip trigger -triggerfile=`.
;
; Depth contract: trigger signatures match the EXACT subscript depth of the
; write, so each write matches exactly one line per command. ^entity
; writes at depths 1-6, ^mesh writes at depths 1-5, and ^meshEdge writes
; at depths 1-4 (the item-13 qualifier leaf is depth 4: ilszme4) are
; logged; deeper writes or
; writes to bare ^entity/^mesh are OUT of contract (loader discipline;
; the daemon reconciles from ^entity truth per record, and rebuild ==
; identity, so an unlogged shape cannot silently poison the projection -
; it only goes stale until the next logged write or a rebuild).
;
; Each line fires ZCHGTRIG (ils/m/zchgtrig.m), which appends
; ^zchg(seq)="<family>,<node-id>,<action>,<asof>" and $INCREMENTs ^zchgSeq.
; Identical re-loads are no-ops ("N trigger file entries not changed"),
; so re-running install_zchgtrig.sh is idempotent.
+^entity(family=:) -commands=S,K,ZK -name=ilszce1 -xecute="do ENT^ZCHGTRIG"
+^entity(family=:,id=:) -commands=S,K,ZK -name=ilszce2 -xecute="do ENT^ZCHGTRIG"
+^entity(family=:,id=:,*) -commands=S,K,ZK -name=ilszce3 -xecute="do ENT^ZCHGTRIG"
+^entity(family=:,id=:,*,*) -commands=S,K,ZK -name=ilszce4 -xecute="do ENT^ZCHGTRIG"
+^entity(family=:,id=:,*,*,*) -commands=S,K,ZK -name=ilszce5 -xecute="do ENT^ZCHGTRIG"
+^entity(family=:,id=:,*,*,*,*) -commands=S,K,ZK -name=ilszce6 -xecute="do ENT^ZCHGTRIG"
+^mesh(id=:) -commands=S,K,ZK -name=ilszcm1 -xecute="do MESH^ZCHGTRIG"
+^mesh(id=:,*) -commands=S,K,ZK -name=ilszcm2 -xecute="do MESH^ZCHGTRIG"
+^mesh(id=:,*,*) -commands=S,K,ZK -name=ilszcm3 -xecute="do MESH^ZCHGTRIG"
+^mesh(id=:,*,*,*) -commands=S,K,ZK -name=ilszcm4 -xecute="do MESH^ZCHGTRIG"
+^mesh(id=:,*,*,*,*) -commands=S,K,ZK -name=ilszcm5 -xecute="do MESH^ZCHGTRIG"
+^meshEdge(work=:) -commands=S,K,ZK -name=ilszme1 -xecute="do MED^ZCHGTRIG"
+^meshEdge(work=:,*) -commands=S,K,ZK -name=ilszme2 -xecute="do MED^ZCHGTRIG"
+^meshEdge(work=:,*,*) -commands=S,K,ZK -name=ilszme3 -xecute="do MED^ZCHGTRIG"
+^meshEdge(work=:,*,*,*) -commands=S,K,ZK -name=ilszme4 -xecute="do MED^ZCHGTRIG"
