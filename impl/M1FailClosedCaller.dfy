// Link X15: Machine-checked fail-closed caller decision core (contract steps D0..D12).
// Proves that:
//   1. Authorized is returned ONLY when every process and framing guard passes:
//      no timeout, no signal, exitCode == 0, empty stderr, no overflow, valid request,
//      exact canonical frame match, approved reason, bounded amount, intent count == 1.
//   2. Exit status 0 alone is NEVER sufficient to authorize (witnessed by empty stdout
//      and strict prefixes).
//   3. Every strict prefix of the expected accepting frame is refused.
//   4. Any non-zero exit code (including a model resource stop) is refused.
//   5. The exact rejection frame returns NotAuthorized (never Authorized).
//   6. Non-vacuity: Authorized, NotAuthorized, and Refused are all reachable.
//
// Zero axioms, zero assume, zero expect. Source-level Dafny proof of the caller model.

module M1FailClosedCaller {
  const MAX_MONEY: int := 9223372036854775807

  // Exact ASCII bytes of: (refund-result-v1 False 0 "" "" "" 0)
  function RejectedFrame(): seq<int> {
    [40, 114, 101, 102, 117, 110, 100, 45, 114, 101, 115, 117, 108, 116, 45, 118, 49, 32,
     70, 97, 108, 115, 101, 32, 48, 32, 34, 34, 32, 34, 34, 32, 34, 34, 32, 48, 41]
  }

  // Exact ASCII bytes of: (refund-result-v1 True 
  function AuthorizedPrefix(): seq<int> {
    [40, 114, 101, 102, 117, 110, 100, 45, 114, 101, 115, 117, 108, 116, 45, 118, 49, 32,
     84, 114, 117, 101, 32]
  }

  datatype Reason = DuplicateCharge | ServiceNotDelivered | ReturnedItem | UnknownReason

  predicate ApprovedReason(r: Reason) {
    r.DuplicateCharge? || r.ServiceNotDelivered? || r.ReturnedItem?
  }

  datatype RequestFields = RequestFields(
    charge: seq<int>,
    request: seq<int>,
    original: int,
    remaining: int,
    enabled: bool,
    isOpened: bool,
    candidate: bool,
    amount: int,
    reason: Reason,
    expectedAcceptFrame: seq<int>
  )

  predicate ValidRequest(req: RequestFields) {
    0 <= req.amount <= MAX_MONEY
    && ApprovedReason(req.reason)
    && |req.expectedAcceptFrame| >= |AuthorizedPrefix()| + 2
    && req.expectedAcceptFrame[..|AuthorizedPrefix()|] == AuthorizedPrefix()
    && req.expectedAcceptFrame != RejectedFrame()
  }

  datatype ParsedFrame =
    | ParseErr
    | Parsed(
        ok: bool,
        amount: int,
        reason: Reason,
        charge: seq<int>,
        request: seq<int>,
        count: int
      )

  datatype ProcessResult = ProcessResult(
    timedOut: bool,
    hasSignal: bool,
    exitCode: int,
    stderrLen: int,
    overflow: bool,
    stdoutBytes: seq<int>,
    parsed: ParsedFrame
  )

  datatype Decision =
    | Authorized(amount: int, reason: Reason)
    | NotAuthorized
    | Refused(step: int)

  function OutputBound(req: RequestFields): int {
    if |req.expectedAcceptFrame| >= |RejectedFrame()| then
      |req.expectedAcceptFrame|
    else
      |RejectedFrame()|
  }

  // Steps D1..D11 of FAIL_CLOSED_CONTRACT.md, in strict order.
  function Decide(req: RequestFields, res: ProcessResult): Decision {
    if res.timedOut then
      Refused(1)                                              // D1: time limit
    else if res.hasSignal then
      Refused(2)                                              // D2: signal termination
    else if res.exitCode != 0 then
      Refused(3)                                              // D3: non-zero exit status
    else if res.stderrLen != 0 then
      Refused(4)                                              // D4: non-empty stderr
    else if res.overflow || |res.stdoutBytes| > OutputBound(req) then
      Refused(5)                                              // D5: output bound exceeded
    else if |res.stdoutBytes| == 0 then
      Refused(6)                                              // D6: empty stdout
    else if res.parsed.ParseErr? then
      Refused(7)                                              // D7: strict parse failed
    else if !res.parsed.ok then
      if res.stdoutBytes == RejectedFrame() then
        NotAuthorized                                         // D8: exact rejection frame
      else
        Refused(8)                                            // D8: malformed False frame
    else if res.parsed.charge != req.charge
         || res.parsed.request != req.request
         || res.parsed.amount != req.amount
         || res.parsed.reason != req.reason then
      Refused(9)                                              // D9: echoed field mismatch
    else if !(0 <= res.parsed.amount <= MAX_MONEY)
         || !ApprovedReason(res.parsed.reason)
         || res.parsed.count != 1 then
      Refused(10)                                             // D10: range / reason / count
    else if !ValidRequest(req) || res.stdoutBytes != req.expectedAcceptFrame then
      Refused(11)                                             // D11: exact frame cross-check
    else
      Authorized(res.parsed.amount, res.parsed.reason)
  }

  // Theorem 1: Authorized implies every fail-closed guard D1..D11 passed.
  lemma AuthorizedImpliesAllGuards(req: RequestFields, res: ProcessResult)
    requires Decide(req, res).Authorized?
    ensures !res.timedOut
    ensures !res.hasSignal
    ensures res.exitCode == 0
    ensures res.stderrLen == 0
    ensures !res.overflow
    ensures |res.stdoutBytes| <= OutputBound(req)
    ensures |res.stdoutBytes| > 0
    ensures res.parsed.Parsed?
    ensures res.parsed.ok
    ensures res.parsed.charge == req.charge
    ensures res.parsed.request == req.request
    ensures res.parsed.amount == req.amount
    ensures res.parsed.reason == req.reason
    ensures 0 <= res.parsed.amount <= MAX_MONEY
    ensures ApprovedReason(res.parsed.reason)
    ensures res.parsed.count == 1
    ensures ValidRequest(req)
    ensures res.stdoutBytes == req.expectedAcceptFrame
    ensures Decide(req, res) == Authorized(req.amount, req.reason)
  {}

  // Theorem 2: Any non-zero exit code (including resource stops) is always refused.
  lemma NonZeroExitAlwaysRefused(req: RequestFields, res: ProcessResult)
    requires !res.timedOut && !res.hasSignal && res.exitCode != 0
    ensures Decide(req, res) == Refused(3)
    ensures !Decide(req, res).Authorized?
  {}

  // Theorem 3: Any strict prefix of the expected accepting frame NEVER authorizes,
  // even when exitCode == 0, stderr is empty, and no timeout/signal/overflow occurred.
  lemma StrictPrefixNeverAuthorizes(req: RequestFields, res: ProcessResult, k: int)
    requires ValidRequest(req)
    requires 0 <= k < |req.expectedAcceptFrame|
    requires res.stdoutBytes == req.expectedAcceptFrame[..k]
    ensures !Decide(req, res).Authorized?
  {}

  // Theorem 4: Exact rejection frame NEVER authorizes (and returns NotAuthorized when clean).
  lemma RejectionFrameNeverAuthorizes(req: RequestFields, res: ProcessResult)
    requires ValidRequest(req)
    requires res.stdoutBytes == RejectedFrame()
    ensures !Decide(req, res).Authorized?
  {}

  // Theorem 5: Exit status 0 alone is NEVER sufficient to authorize (concrete witness).
  lemma ExitZeroAloneInsufficient()
    ensures exists req: RequestFields, res: ProcessResult ::
      ValidRequest(req)
      && !res.timedOut && !res.hasSignal && res.exitCode == 0
      && res.stderrLen == 0 && !res.overflow
      && Decide(req, res).Refused?
  {
    var frame := AuthorizedPrefix() + [48, 41];
    var req := RequestFields([99], [114], 100, 60, true, true, true, 40, ReturnedItem, frame);
    var res := ProcessResult(false, false, 0, 0, false, [], ParseErr);
    assert ValidRequest(req);
    assert Decide(req, res) == Refused(6);
  }

  // Theorem 6: Non-vacuity — all three decision outcomes are reachable.
  lemma NonVacuityAllOutcomesReachable()
    ensures (exists req, res :: ValidRequest(req) && Decide(req, res).Authorized?)
    ensures (exists req, res :: ValidRequest(req) && Decide(req, res).NotAuthorized?)
    ensures (exists req, res :: ValidRequest(req) && Decide(req, res).Refused?)
  {
    var frame := AuthorizedPrefix() + [52, 48, 41];
    var req := RequestFields([99], [114], 100, 60, true, true, true, 40, ReturnedItem, frame);
    assert ValidRequest(req);

    var resAuth := ProcessResult(
      false, false, 0, 0, false, frame,
      Parsed(true, 40, ReturnedItem, [99], [114], 1)
    );
    assert Decide(req, resAuth) == Authorized(40, ReturnedItem);

    var resRej := ProcessResult(
      false, false, 0, 0, false, RejectedFrame(),
      Parsed(false, 0, UnknownReason, [], [], 0)
    );
    assert Decide(req, resRej) == NotAuthorized;

    var resRef := ProcessResult(false, false, 2, 0, false, frame, ParseErr);
    assert Decide(req, resRef) == Refused(3);
  }
}
