% SWI-Prolog policy rules for the finance refunds example domain.

:- dynamic has_role/2.

unknown_reason(
    'MISSING_KYC',
    'Customer KYC verification status is unknown.',
    'Fetch customer KYC status before retrying.'
) :-
    action('issue_refund'),
    \+ state_fact('kyc_verified', _).

violation(
    'FRAUD_FLAGGED',
    'Customer account is flagged for fraud.',
    'issue_refund -> fraud_flag=true -> block',
    'Escalate to fraud team; do not issue refund.'
) :-
    action('issue_refund'),
    state_fact('fraud_flag', true).

violation(
    'APPROVAL_REQUIRED',
    'Refunds over 100 require manager approval.',
    'issue_refund -> amount>100 -> no_approver',
    'Obtain manager approval and pass approved_by.'
) :-
    action('issue_refund'),
    action_param('amount', Amt),
    number(Amt),
    Amt > 100,
    \+ action_param('approved_by', _).

violation(
    'INVALID_APPROVER',
    'Approver does not hold the manager role.',
    'issue_refund -> approver -> not_manager',
    'Use an approver with the manager role.'
) :-
    action('issue_refund'),
    action_param('amount', Amt),
    number(Amt),
    Amt > 100,
    action_param('approved_by', Approver),
    \+ has_role(Approver, 'manager').
