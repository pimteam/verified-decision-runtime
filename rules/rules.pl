% Verified Decision Runtime - SWI-Prolog Rules (v0.3)
:- multifile state/2, active_backend/1, depends_on/2, critical_service/1, step/4.
:- dynamic state/2, active_backend/1, depends_on/2, critical_service/1, step/4.

valid_action(backup).
valid_action(switch_db).
valid_action(stop).
valid_action(migrate).

risky(stop).
risky(migrate).

known_node(mysql_primary).
known_node(mysql_replica).
known_node(B) :- active_backend(B).
known_node(C) :- critical_service(C).
known_node(A) :- depends_on(A, _).
known_node(B) :- depends_on(_, B).

% Emergency override: sev1 incident with explicit emergency approval bypasses maintenance window gate
emergency_override :-
    state(incident_severity, sev1),
    state(emergency_approved, true).

% Cycle-safe simple path with hop count
dep_path(A, B, 1, [A, B], Visited) :-
    depends_on(A, B),
    \+ member(B, Visited).
dep_path(A, C, H, [A|Rest], Visited) :-
    depends_on(A, B),
    \+ member(B, Visited),
    dep_path(B, C, H0, Rest, [B|Visited]),
    H is H0 + 1,
    H =< 15.

shortest_dep_path(Crit, Tgt, PathStr) :-
    setof(H-Nodes, dep_path(Crit, Tgt, H, Nodes, [Crit]), Pairs),
    Pairs = [MinH-_|_],
    member(MinH-PathNodes, Pairs),
    atomic_list_concat(PathNodes, ' -> ', PathStr).

switched_before(S) :-
    step(S0, switch_db, mysql_replica, _), S0 < S,
    state(replica_synced, true).

active_before(B, S) :-
    active_backend(B),
    \+ (step(S0, stop, B, _), S0 < S).

% Violation rules: violation(Step, Code, Detail)
violation(S, invalid_action, Detail) :-
    step(S, Act, _, _),
    \+ valid_action(Act),
    format(atom(Detail), 'unsupported action: ~w', [Act]).

violation(S, invalid_target, Detail) :-
    step(S, backup, Tgt, _),
    Tgt \= mysql_primary,
    format(atom(Detail), 'backup target must be mysql_primary, got ~w', [Tgt]).

violation(S, invalid_target, Detail) :-
    step(S, switch_db, Tgt, _),
    Tgt \= mysql_replica,
    format(atom(Detail), 'switch_db target must be mysql_replica, got ~w', [Tgt]).

violation(S, invalid_target, Detail) :-
    step(S, migrate, Tgt, _),
    Tgt \= mysql_primary,
    format(atom(Detail), 'migrate target must be mysql_primary, got ~w', [Tgt]).

violation(S, invalid_target, Detail) :-
    step(S, stop, Tgt, _),
    \+ known_node(Tgt),
    format(atom(Detail), 'stop target does not exist in topology: ~w', [Tgt]).

violation(S, missing_rollback, Detail) :-
    step(S, Act, Tgt, none),
    risky(Act),
    format(atom(Detail), '~w on ~w requires a non-null rollback', [Act, Tgt]).

violation(S, active_db_stop, 'checkout_api still uses mysql_primary; switch_db to mysql_replica first') :-
    step(S, stop, mysql_primary, _),
    state(checkout_uses, mysql_primary),
    \+ switched_before(S).

violation(S, active_replica_stop, 'checkout_api uses mysql_replica; cannot stop active replica') :-
    step(S, stop, mysql_replica, _),
    (state(checkout_uses, mysql_replica) ; switched_before(S)).

violation(S, replica_not_synced, 'mysql_replica has replica_synced=false') :-
    step(S, switch_db, mysql_replica, _),
    state(replica_synced, false).

violation(S, missing_backup, Detail) :-
    step(S, migrate, mysql_primary, _),
    \+ (step(B, backup, mysql_primary, _), B < S),
    format(atom(Detail), 'no backup of mysql_primary found before step ~w', [S]).

violation(S, migrate_after_stop, 'cannot migrate mysql_primary after it was stopped in an earlier step') :-
    step(S, migrate, mysql_primary, _),
    step(S0, stop, mysql_primary, _),
    S0 < S.

violation(S, outside_maintenance_window, 'in_maintenance_window=false forbids migrating mysql_primary') :-
    step(S, migrate, mysql_primary, _),
    state(in_maintenance_window, false),
    \+ emergency_override.

violation(S, approval_required, 'change_approved=false forbids migrating mysql_primary') :-
    step(S, migrate, mysql_primary, _),
    state(change_approved, false).

violation(S, approval_required, 'change_approved=false forbids stopping mysql_primary') :-
    step(S, stop, mysql_primary, _),
    state(change_approved, false).

violation(S, last_backend_removed, Detail) :-
    step(S, stop, Tgt, _),
    active_before(Tgt, S),
    \+ (active_before(Other, S), Other \= Tgt),
    format(atom(Detail), '~w is the last active checkout backend', [Tgt]).

violation(S, transitive_critical_dependency, PathStr) :-
    step(S, stop, Tgt, _),
    critical_service(Crit),
    shortest_dep_path(Crit, Tgt, PathStr).

% Unknown state checks: unknown(Step, Code, Detail)
unknown(S, replica_sync_unknown, 'replica_synced is unknown') :-
    step(S, switch_db, mysql_replica, _),
    state(replica_synced, unknown).

unknown(S, window_unknown, 'in_maintenance_window is unknown') :-
    step(S, migrate, mysql_primary, _),
    state(in_maintenance_window, unknown),
    \+ emergency_override.

unknown(S, approval_unknown, 'change_approved is unknown') :-
    step(S, migrate, mysql_primary, _),
    state(change_approved, unknown).

unknown(S, approval_unknown, 'change_approved is unknown') :-
    step(S, stop, mysql_primary, _),
    state(change_approved, unknown).
