(* Link X10 (Part 2, cake_compile_heap): Composes LE-0004 (refund_profile_a_sl_halt) with
   forge_refundExitStub (cml_exit_success_steps, cml_exit_nonzero_steps).
   Proves: every halting run of the refund program reaching the 64-bit cml_exit stub maps:
     - Success -> 2 ARM8 steps to syscall exit_group(0) with full rendered decision on fd 1
     - Resource_limit_hit -> 3 ARM8 steps to syscall exit_group(2) (NEVER exit 0!)
   Zero axioms beyond bool, DISK_THM only. *)
open preamble arm8Theory targetSemTheory
     forge_refundCmlMainSlideTheory forge_refundLExitTheory forge_refundExitStubTheory;

val _ = Globals.max_print_depth := 60;
fun pr s = (print (s ^ "\n"); TextIO.flushOut TextIO.stdOut);
fun tags name th = let val (ors,axs) = Tag.dest_tag (Thm.tag th) in
  if null (hyp th) andalso null axs andalso List.all (fn x => x = "DISK_THM") ors then ()
  else raise Fail ("Unexpected assumptions: " ^ name ^ " oracles=" ^ String.concatWith "," ors) end;

val _ = OS.FileSys.chDir (valOf (OS.Process.getEnv "FORGE_HOL_OUT"));
val _ = new_theory "forge_refundExitStep";
val failed = ref ([] : string list);
fun thm name goal tac =
  (let val th = save_thm (name, Tactical.TAC_PROOF (([], goal), tac))
   in tags name th; pr ("CHECKED " ^ name ^ "\n" ^ thm_to_string th); th end)
  handle e => (pr ("LEMMA_FAILED " ^ name ^ " " ^ General.exnMessage e); raise e);

val run_def = DB.fetch "forge_refundCmlMainSlide" "arm8_run_def";
val halt_thm = DB.fetch "forge_refundLExit" "refund_profile_a_sl_halt";
val exit_ok = DB.fetch "forge_refundExitStub" "cml_exit_success_steps";
val exit_nonzero = DB.fetch "forge_refundExitStub" "cml_exit_nonzero_steps";

val run2_thm = thm "arm8_run_2_eq"
  ``!s s1 s2. NextStateARM8 s = SOME s1 /\ NextStateARM8 s1 = SOME s2 ==> arm8_run 2 s = SOME s2``
  (rpt strip_tac >> `2 = SUC (SUC 0)` by EVAL_TAC >> pop_assum (fn th => PURE_ONCE_REWRITE_TAC [th]) >>
   simp [run_def]);

val run3_thm = thm "arm8_run_3_eq"
  ``!s s1 s2 s3. NextStateARM8 s = SOME s1 /\ NextStateARM8 s1 = SOME s2 /\ NextStateARM8 s2 = SOME s3 ==> arm8_run 3 s = SOME s3``
  (rpt strip_tac >> `3 = SUC (SUC (SUC 0))` by EVAL_TAC >> pop_assum (fn th => PURE_ONCE_REWRITE_TAC [th]) >>
   simp [run_def]);

val (h_ante, h_conc) = dest_imp (concl halt_thm);
val (msv, h_body) = dest_exists h_conc;
val (h_init, h_eval) = dest_conj h_body;
val comp_goal = mk_imp (h_ante,
  mk_exists (msv, mk_conj (h_init,
    ``!k t ms' st' exit_pc.
        evaluate (refund_mc (sl + 0x1000040D0w) envmc) (basis_ffi no_ext cl fs) k ^msv = (Halt t, ms', st') /\
        cml_exit_stub_pre exit_pc ms' ==>
        (t = Success /\
         (?ms_svc. arm8_run 2 ms' = SOME ms_svc /\ ms_svc.PC = exit_pc + 12w /\
                   ms_svc.REG 0w = 0w /\ ms_svc.REG 8w = 94w) /\
         fd1_written st'.io_events = explode (refund_render_fields
           (refund_fields charge request original remaining enabled opened candidate amount reason))) \/
        (t = Resource_limit_hit /\
         (?ms_svc. arm8_run 3 ms' = SOME ms_svc /\ ms_svc.PC = exit_pc + 12w /\
                   ms_svc.REG 0w = 2w /\ ms_svc.REG 8w = 94w /\
                   w2n (ms_svc.REG 0w) MOD 256 <> 0 /\ (w2w (ms_svc.REG 0w) : word32) <> 0w) /\
         fd1_written st'.io_events <<= explode (refund_render_fields
           (refund_fields charge request original remaining enabled opened candidate amount reason)))``)));

val exit_comp = thm "refund_profile_a_sl_exit_never_zero_on_resource_stop" comp_goal
  (DISCH_TAC >> first_assum (strip_assume_tac o MATCH_MP halt_thm) >>
   qexists_tac `ms` >> conj_tac >- asm_rewrite_tac [] >>
   rpt strip_tac >>
   qpat_x_assum `!k t ms' st'. _` (drule_then strip_assume_tac)
   >- (DISJ1_TAC >> asm_rewrite_tac [] >> imp_res_tac exit_ok >> imp_res_tac run2_thm >> metis_tac [])
   >- (DISJ2_TAC >> asm_rewrite_tac [] >> imp_res_tac exit_nonzero >> imp_res_tac run3_thm >> metis_tac []));

val _ = if null (!failed) then () else raise Fail ("failed: " ^ String.concatWith " " (rev (!failed)));
val _ = List.app (fn (n, th) => tags n th) (DB.theorems "forge_refundExitStep" @ DB.definitions "forge_refundExitStep");
val closure = "forge_refundExitStep" :: Theory.ancestry "forge_refundExitStep";
val axs = List.concat (map (fn n => map (fn (a, _) => n ^ "." ^ a) (DB.axioms n)) closure);
val _ = List.app (fn a => pr ("CLOSURE_AXIOM " ^ a)) axs;
val _ = if length axs = 4 andalso List.all (fn a => String.isPrefix "bool." a) axs
        then pr "CONTROL_OK closure axioms are exactly the four of bool"
        else raise Fail "unexpected closure axioms";
val _ = pr ("STORED_THEOREMS " ^ Int.toString (length (DB.theorems "forge_refundExitStep")));
val _ = export_theory ();
val _ = pr "EXACT_COMPLETE";
val _ = OS.Process.exit OS.Process.success;
