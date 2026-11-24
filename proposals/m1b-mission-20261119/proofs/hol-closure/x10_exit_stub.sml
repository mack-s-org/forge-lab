(* Link X10 (Part 1, arm8-heap): Machine-checked L3 ARMv8 step theorems for the 64-bit direct-syscall
   Linux ARM64 cml_exit stub:
     exit_pc + 0:  cbz  x0, #8       (0xb4000040)  -- tests ALL 64 bits of x0!
     exit_pc + 4:  mov  x0, #2       (0xd2800040)  -- executed iff 64-bit x0 <> 0w
     exit_pc + 8:  mov  x8, #94      (0xd2800bc8)  -- Linux ARM64 SYS_exit_group
     exit_pc + 12: svc  #0           (0xd4000001)  -- kernel syscall boundary
   Pure kernel proof (no external SAT solver); zero axioms beyond bool, DISK_THM only. *)
open HolKernel Parse boolLib bossLib arm8Theory arm8_stepTheory alignmentTheory wordsTheory wordsLib;

val _ = Globals.max_print_depth := 60;
fun pr s = (print (s ^ "\n"); TextIO.flushOut TextIO.stdOut);
fun tags name th = let val (ors,axs) = Tag.dest_tag (Thm.tag th) in
  if null (hyp th) andalso null axs andalso List.all (fn x => x = "DISK_THM") ors then ()
  else raise Fail ("Unexpected assumptions: " ^ name ^ " oracles=" ^ String.concatWith "," ors) end;

val _ = OS.FileSys.chDir (valOf (OS.Process.getEnv "FORGE_HOL_OUT"));
val _ = new_theory "forge_refundExitStub";
val failed = ref ([] : string list);
fun thm name goal tac =
  (let val th = save_thm (name, Tactical.TAC_PROOF (([], goal), tac))
   in tags name th; pr ("CHECKED " ^ name ^ "\n" ^ thm_to_string th); th end)
  handle e => (pr ("LEMMA_FAILED " ^ name ^ " " ^ General.exnMessage e); raise e);

val cbz_thms = arm8_stepLib.arm8_step_hex "b4000040";  (* cbz x0, #8 *)
val mov2_thm = hd (arm8_stepLib.arm8_step_hex "d2800040");  (* mov x0, #2 *)
val mov94_thm = hd (arm8_stepLib.arm8_step_hex "d2800bc8"); (* mov x8, #94 *)
val _ = pr ("CBZ_CASES " ^ Int.toString (length cbz_thms));
val _ = List.app (fn th => pr ("STEP_THM " ^ thm_to_string th)) (cbz_thms @ [mov2_thm, mov94_thm]);

val stub_pre_def = new_definition ("cml_exit_stub_pre_def",
  ``cml_exit_stub_pre (pc:word64) (s:arm8_state) <=>
      ~s.SCTLR_EL1.E0E /\ ~s.SCTLR_EL1.SA0 /\ ~s.TCR_EL1.TBI0 /\ ~s.TCR_EL1.TBI1 /\
      s.PSTATE.EL = 0w /\ s.exception = NoException /\ aligned 2 pc /\ s.PC = pc /\
      s.MEM pc = 0x40w /\ s.MEM (pc + 1w) = 0x00w /\ s.MEM (pc + 2w) = 0x00w /\ s.MEM (pc + 3w) = 0xb4w /\
      s.MEM (pc + 4w) = 0x40w /\ s.MEM (pc + 5w) = 0x00w /\ s.MEM (pc + 6w) = 0x80w /\ s.MEM (pc + 7w) = 0xd2w /\
      s.MEM (pc + 8w) = 0xc8w /\ s.MEM (pc + 9w) = 0x0bw /\ s.MEM (pc + 10w) = 0x80w /\ s.MEM (pc + 11w) = 0xd2w``);

val al2_4_8 = prove (``aligned 2 (4w:word64) /\ aligned 2 (8w:word64)``, EVAL_TAC);
val al2_add = prove (``!pc:word64. aligned 2 pc ==> aligned 2 (pc + 4w) /\ aligned 2 (pc + 8w)``,
  rpt strip_tac >> metis_tac [alignmentTheory.aligned_add_sub, al2_4_8]);

val WORD_EQ_TAC = SIMP_TAC (std_ss ++ wordsLib.WORD_ARITH_ss ++ wordsLib.WORD_ARITH_EQ_ss) [];

fun has_eq_zero th = List.exists (fn h => is_eq h andalso (aconv (rhs h) ``0w:word64`` orelse aconv (lhs h) ``0w:word64``)) (hyp th);
val cbz_zero_thm = valOf (List.find has_eq_zero cbz_thms);
val cbz_nz_thm = valOf (List.find (not o has_eq_zero) cbz_thms);

val s_var = ``s:arm8_state``;

(* Theorem 1 (Success path): s.REG 0w = 0w ==> 2 L3 ARMv8 steps reach pc + 12w with x0 = 0w, x8 = 94w *)
val exit_ok = thm "cml_exit_success_steps"
  ``!pc s. cml_exit_stub_pre pc s /\ s.REG 0w = 0w ==>
      ?s1 s2. NextStateARM8 s = SOME s1 /\ NextStateARM8 s1 = SOME s2 /\
              s2.PC = pc + 12w /\ s2.REG 0w = 0w /\ s2.REG 8w = 94w``
  (rpt strip_tac >>
   `aligned 2 (pc + 4w) /\ aligned 2 (pc + 8w)` by (fs [stub_pre_def] >> imp_res_tac al2_add >> fs []) >>
   mp_tac (DISCH_ALL cbz_zero_thm) >> fs [stub_pre_def] >> strip_tac >>
   qmatch_asmsub_abbrev_tac `NextStateARM8 s = SOME st1` >>
   `st1.SCTLR_EL1 = s.SCTLR_EL1 /\ st1.TCR_EL1 = s.TCR_EL1 /\ st1.PSTATE = s.PSTATE /\
    st1.exception = s.exception /\ st1.MEM = s.MEM /\ st1.REG = s.REG /\ st1.PC = pc + 8w`
     by (qunabbrev_tac `st1` >> fs []) >>
   mp_tac (INST [s_var |-> ``st1:arm8_state``] (DISCH_ALL mov94_thm)) >>
   `pc + 8w + 1w = pc + 9w /\ pc + 8w + 2w = pc + 10w /\ pc + 8w + 3w = pc + 11w /\ pc + 8w + 4w = pc + 12w` by WORD_EQ_TAC >>
   fs [stub_pre_def] >> strip_tac >>
   qmatch_asmsub_abbrev_tac `NextStateARM8 st1 = SOME st2` >>
   unabbrev_all_tac >> fs [combinTheory.APPLY_UPDATE_THM]);

(* Theorem 2 (Resource-stop path): s.REG 0w <> 0w (ANY non-zero 64-bit word!) ==>
   3 L3 ARMv8 steps reach pc + 12w with x0 = 2w, x8 = 94w, w2n x0 MOD 256 <> 0, w2w x0 <> 0w *)
val exit_nonzero = thm "cml_exit_nonzero_steps"
  ``!pc s. cml_exit_stub_pre pc s /\ s.REG 0w <> 0w ==>
      ?s1 s2 s3. NextStateARM8 s = SOME s1 /\ NextStateARM8 s1 = SOME s2 /\ NextStateARM8 s2 = SOME s3 /\
                 s3.PC = pc + 12w /\ s3.REG 0w = 2w /\ s3.REG 8w = 94w /\
                 w2n (s3.REG 0w) MOD 256 <> 0 /\ (w2w (s3.REG 0w) : word32) <> 0w``
  (rpt strip_tac >>
   `aligned 2 (pc + 4w) /\ aligned 2 (pc + 8w)` by (fs [stub_pre_def] >> imp_res_tac al2_add >> fs []) >>
   mp_tac (DISCH_ALL cbz_nz_thm) >> fs [stub_pre_def] >> strip_tac >>
   qmatch_asmsub_abbrev_tac `NextStateARM8 s = SOME st1` >>
   `st1.SCTLR_EL1 = s.SCTLR_EL1 /\ st1.TCR_EL1 = s.TCR_EL1 /\ st1.PSTATE = s.PSTATE /\
    st1.exception = s.exception /\ st1.MEM = s.MEM /\ st1.REG = s.REG /\ st1.PC = pc + 4w`
     by (qunabbrev_tac `st1` >> fs []) >>
   mp_tac (INST [s_var |-> ``st1:arm8_state``] (DISCH_ALL mov2_thm)) >>
   `pc + 4w + 1w = pc + 5w /\ pc + 4w + 2w = pc + 6w /\ pc + 4w + 3w = pc + 7w /\ pc + 4w + 4w = pc + 8w` by WORD_EQ_TAC >>
   fs [stub_pre_def] >> strip_tac >>
   qmatch_asmsub_abbrev_tac `NextStateARM8 st1 = SOME st2` >>
   `st2.SCTLR_EL1 = s.SCTLR_EL1 /\ st2.TCR_EL1 = s.TCR_EL1 /\ st2.PSTATE = s.PSTATE /\
    st2.exception = s.exception /\ st2.MEM = s.MEM /\ st2.REG = (0w =+ 2w) s.REG /\ st2.PC = pc + 8w`
     by (qunabbrev_tac `st2` >> fs []) >>
   mp_tac (INST [s_var |-> ``st2:arm8_state``] (DISCH_ALL mov94_thm)) >>
   `pc + 8w + 1w = pc + 9w /\ pc + 8w + 2w = pc + 10w /\ pc + 8w + 3w = pc + 11w /\ pc + 8w + 4w = pc + 12w` by WORD_EQ_TAC >>
   fs [stub_pre_def] >> strip_tac >>
   qmatch_asmsub_abbrev_tac `NextStateARM8 st2 = SOME st3` >>
   unabbrev_all_tac >> fs [combinTheory.APPLY_UPDATE_THM] >> EVAL_TAC);

(* Negative control proved in HOL4: 32-bit/8-bit truncation maps 2^32 and 256 to 0 (old C defect),
   whereas our 64-bit cbz x0 stub maps BOTH 2^32 and 256 to exit code 2! *)
val neg_trunc = thm "neg_old_32bit_exit_truncates_2_32_and_256_to_zero"
  ``(0x100000000w:word64) <> 0w /\ (w2w (0x100000000w:word64) : word32) = 0w /\
    w2n (0x100000000w:word64) MOD 256 = 0 /\
    (256w:word64) <> 0w /\ w2n (256w:word64) MOD 256 = 0``
  (EVAL_TAC);

val _ = if null (!failed) then () else raise Fail ("failed: " ^ String.concatWith " " (rev (!failed)));
val _ = List.app (fn (n, th) => tags n th) (DB.theorems "forge_refundExitStub" @ DB.definitions "forge_refundExitStub");
val closure = "forge_refundExitStub" :: Theory.ancestry "forge_refundExitStub";
val axs = List.concat (map (fn n => map (fn (a, _) => n ^ "." ^ a) (DB.axioms n)) closure);
val _ = List.app (fn a => pr ("CLOSURE_AXIOM " ^ a)) axs;
val _ = if length axs = 4 andalso List.all (fn a => String.isPrefix "bool." a) axs
        then pr "CONTROL_OK closure axioms are exactly the four of bool"
        else raise Fail "unexpected closure axioms";
val _ = pr ("STORED_THEOREMS " ^ Int.toString (length (DB.theorems "forge_refundExitStub")));
val _ = export_theory ();
val _ = pr "EXACT_COMPLETE";
val _ = OS.Process.exit OS.Process.success;
