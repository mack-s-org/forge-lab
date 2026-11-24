(* Link X8 (model-side trace glue): theory forge_refundX8Glue.
   Instantiates the generic trace refinement core (forge_machineTrace / forge_machineTracePrefix)
   with the ARMv8 refund machine and composes with MT-0001 (forge_refundModelFrameTot) and MF-0002
   (forge_refundModelFrame) to store ML-01..ML-04 and G5 (XG_compose):
     IF a trace satisfies trace_ok with P = arm8_target.proj dm and G = refund_trace_guard dm
     from ms0 (reached after 27 entry steps), THEN the machine with the environment constructed
     from that trace meets M3's exported-contract decision clause and emits trace_events as a prefix.
   Zero axioms beyond bool, DISK_THM only. No hardcoded paths (uses FORGE_X8_DIR / FORGE_HOL_OUT). *)
open preamble;
val _ = Globals.max_print_depth := 60;
fun pr s = (print (s ^ "\n"); TextIO.flushOut TextIO.stdOut);
val _ = (load "Timeout"; pr "TIMEOUT_HELPER Timeout.apply loaded")
  handle e => (pr ("TIMEOUT_LOAD_FAILED " ^ General.exnMessage e); raise e);
fun trunc n s = if size s <= n then s else String.substring (s, 0, n) ^ " ...";
val GUARD_GRACE = 15;
val GUARD_HARD = 300;
fun guarded_apply (secs : int) (f : unit -> 'a) : 'a =
  let
    val self = Thread.self ()
    val lock = Mutex.mutex ()
    val finished = ref false
    val start = Time.now ()
    fun is_finished () : bool =
      (Mutex.lock lock; let val b = !finished in Mutex.unlock lock; b end)
    fun since () : int = LargeInt.toInt (Time.toSeconds (Time.- (Time.now (), start)))
    fun dog () : unit =
      if is_finished () then ()
      else if since () < secs + GUARD_GRACE then (OS.Process.sleep (Time.fromSeconds 1); dog ())
      else if since () >= secs + GUARD_HARD then
        (pr ("WATCHDOG_HARD_EXIT step still running after " ^ Int.toString (since ()) ^ " s");
         Posix.Process.exit 0w3)
      else
        (Mutex.lock lock;
         (if !finished then () else (Thread.interrupt self handle _ => ()));
         Mutex.unlock lock;
         OS.Process.sleep (Time.fromSeconds 5);
         dog ())
    val _ = Thread.fork (fn () => (dog () handle _ => ()), [])
    fun finish () : unit = (Mutex.lock lock; finished := true; Mutex.unlock lock)
    fun run () = (Thread.setAttributes [Thread.InterruptState Thread.InterruptAsynch]; f ())
  in
    (Timeout.apply (Time.fromSeconds (Int.toLarge secs)) run () before finish ())
    handle e => (finish (); raise e)
  end;
val _ = metisTools.limit := {time = SOME 20.0, infs = NONE};
fun tags name th = let val (ors,axs) = Tag.dest_tag (Thm.tag th) in
  if null (hyp th) andalso null axs andalso List.all (fn x => x = "DISK_THM") ors then ()
  else raise Fail ("Unexpected assumptions: " ^ name ^ " oracles=" ^ String.concatWith "," ors) end;
fun showg tag ((asl, w) : goal) = (pr ("SHOW " ^ tag);
   List.app (fn a => pr ("  ASM " ^ trunc 600 (term_to_string a))) asl;
   pr ("  GOAL " ^ trunc 2500 (term_to_string w)));
fun tlim secs (tac : tactic) (g : goal) (ctxt : Context.t) =
  guarded_apply secs (fn () => tac g ctxt)
  handle Timeout.TIMEOUT _ => (pr ("TIMEOUT_CANDIDATE after " ^ Int.toString secs ^ " s");
                               raise mk_HOL_ERR "X8" "tlim" "time limit");

val _ = OS.FileSys.chDir (valOf (OS.Process.getEnv "FORGE_HOL_OUT"));
val _ = new_theory "forge_refundX8Glue";
val failed = ref ([] : string list);
fun chk name th = (tags name th; pr ("CHECKED " ^ name ^ "\n" ^ thm_to_string th));

val XG_PROOF_MODE = true;
val X8DIR = valOf (OS.Process.getEnv "FORGE_X8_DIR");
val TRDIR = valOf (OS.Process.getEnv "FORGE_TR_DIR");
val _ = use (X8DIR ^ "/xg_common.sml");
val _ = use (X8DIR ^ "/xg_steps.sml");
val TR_LEMMAS = XG_LEMMAS;
val _ = use (TRDIR ^ "/tr_prove.sml");

val _ = pr ("FAILED_LIST " ^ String.concatWith " " (rev (!failed)));
val _ = if null (!failed) then () else raise Fail ("failed: " ^ String.concatWith " " (rev (!failed)));
val _ = if null (!XG_PROBLEMS) then () else raise Fail ("xg_problems: " ^ String.concatWith " " (rev (!XG_PROBLEMS)));
val THY = "forge_refundX8Glue";
val _ = List.app (fn (n, th) => tags n th) (DB.theorems THY @ DB.definitions THY);
val closure = THY :: Theory.ancestry THY;
val axs = List.concat (map (fn n => map (fn (a, _) => n ^ "." ^ a) (DB.axioms n)) closure);
val _ = List.app (fn a => pr ("CLOSURE_AXIOM " ^ a)) axs;
val _ = if length axs = 4 andalso List.all (fn a => String.isPrefix "bool." a) axs
        then pr "CONTROL_OK closure axioms are the four of bool"
        else raise Fail "closure axioms are not the four of bool";
val REQUIRED = map #1 (List.filter #4 XG_LEMMAS);
val _ = if List.all (fn n => Lib.mem n (!stored_names)) REQUIRED
        then pr ("CONTROL_OK all " ^ Int.toString (length REQUIRED) ^ " required X8 glue lemmas stored")
        else raise Fail "a required X8 glue lemma is missing";
val _ = pr ("STORED_THEOREMS " ^ Int.toString (length (DB.theorems THY)));
val _ = pr ("STORED_DEFINITIONS " ^ Int.toString (length (DB.definitions THY)));
val _ = pr ("CLOSURE_NODES " ^ Int.toString (length closure));
val _ = export_theory ();
val _ = pr "EXACT_COMPLETE";
val _ = OS.Process.exit OS.Process.success;
