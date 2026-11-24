(* Link X4: Machine-checked satisfiability of ALL premises of refund_profile_a_sl AND
   refund_profile_a_sl_shape for EVERY permitted slide sl (slide_ok sl) and EVERY refund request.
   Replaces the single-slide witness at 0x4000 (fs-r4-0001) with a universal theorem over all sl
   satisfying slide_ok sl = (aligned 12 sl /\ sl <=+ 0xFFFFFFFEFFFCF0CFw).
   Pure kernel proof (no external SAT solver); zero axioms beyond bool, DISK_THM only. *)
open preamble arm8Theory arm8_stepTheory alignmentTheory miscTheory wordsLib targetSemTheory
     forge_refundCmlMainStepTheory forge_loaderMemLemmasTheory forge_refundImageTheory
     forge_refundLoaderMemoryTheory forge_refundStartupBridgeTheory forge_refundSlideEntryTheory
     forge_refundSlideDomainsTheory forge_refundSlideInstalledTheory forge_refundSlideProfileATheory
     forge_refundEnvModelTheory forge_refundInputSatTheory;

val _ = Globals.max_print_depth := 60;
fun pr s = (print (s ^ "\n"); TextIO.flushOut TextIO.stdOut);
fun tags name th = let val (ors,axs) = Tag.dest_tag (Thm.tag th) in
  if null (hyp th) andalso null axs andalso List.all (fn x => x = "DISK_THM") ors then ()
  else raise Fail ("Unexpected assumptions: " ^ name ^ " oracles=" ^ String.concatWith "," ors) end;
fun show_tac tag (g as (asl, w)) = (pr ("SHOW " ^ tag);
   List.app (fn a => let val t = term_to_string a in pr ("  ASM " ^ String.substring (t, 0, Int.min (300, size t))) end) asl;
   pr ("  GOAL " ^ String.substring (term_to_string w, 0, Int.min (1200, size (term_to_string w)))); ALL_TAC g);

val _ = OS.FileSys.chDir (valOf (OS.Process.getEnv "FORGE_HOL_OUT"));
val _ = new_theory "forge_refundAllSlidesSat";
val failed = ref ([] : string list);
fun thm name goal tac =
  (let val th = save_thm (name, Tactical.TAC_PROOF (([], goal), tac))
   in tags name th; pr ("CHECKED " ^ name ^ "\n" ^ thm_to_string th); th end)
  handle e => (pr ("LEMMA_FAILED " ^ name ^ " " ^ General.exnMessage e); raise e);

val image_def = DB.fetch "forge_refundImage" "refund_image_mem_def";
val len_text = DB.fetch "forge_refundImage" "refund_file_text_length";
val len_bm = DB.fetch "forge_refundImage" "refund_file_bitmap_length";
val slide_def = DB.fetch "forge_refundSlideEntry" "slide_ok_def";
val slide_ex = DB.fetch "forge_refundSlideEntry" "slide_ok_examples";
val entry_sl_def = DB.fetch "forge_refundSlideEntry" "refund_entry_pre_sl_def";
val clear_sl_def = DB.fetch "forge_refundSlideEntry" "refund_heap_clear_sl_def";
val clear_range = DB.fetch "forge_refundSlideEntry" "refund_heap_clear_sl_range";
val env_ok_sl_def = DB.fetch "forge_refundSlideProfileA" "refund_env_ok_sl_def";
val abs_at = DB.fetch "forge_refundSlideProfileA" "refund_abs_ffi_contract_at";
val env_def = DB.fetch "forge_refundEnvModel" "refund_abs_env_def";
val id_ok = DB.fetch "forge_refundEnvModel" "refund_id_interfer_ok";
val sat_fs_wf = DB.fetch "forge_refundInputSat" "sat_fs_wfFS";
val sat_fs_std = DB.fetch "forge_refundInputSat" "sat_fs_STD_streams";
val sat_fs_stdin = DB.fetch "forge_refundInputSat" "sat_fs_stdin_content";
val sat_cl_wf = DB.fetch "forge_refundInputSat" "sat_cl_wfcl";
val PROF = DB.fetch "forge_refundSlideProfileA" "refund_profile_a_sl";

fun w64 n = wordsSyntax.mk_wordii (n, 64);
fun le n = List.tabulate (8, fn k => wordsSyntax.mk_wordii ((n div (IntInf.toInt (IntInf.pow (256, k)))) mod 256, 8));

val WORD_EQ_TAC = SIMP_TAC (std_ss ++ wordsLib.WORD_ARITH_ss ++ wordsLib.WORD_ARITH_EQ_ss) [];

(* Fixed aligned 128 KiB heap region strictly below 0x100000000:
   Since slide_ok sl => sl <=+ 0xFFFFFFFEFFFCF0CFw, 0x100000000w + sl NEVER wraps past 2^64,
   so [0x100000000w + sl, 0x100030F30w + sl) is ALWAYS >=+ 0x100000000w and therefore
   100% disjoint from [0x10000000w, 0x10020000w) for EVERY permitted slide sl! *)
val h0 = 0x10000000;
val stk0 = 0x10010000;
val e0 = 0x10020000;
val slots = listSyntax.mk_list (le h0 @ le stk0 @ le e0, ``:word8``);

val mem_all_def = new_definition ("sat_mem_all_def", ``sat_mem_all (sl:word64) (a:word64) =
   if a - (0x100000000w + sl) <+ 163840w then EL (w2n (a - (0x100000000w + sl))) (TAKE 163840 refund_file)
   else if a - (0x10002C018w + sl) <+ 20248w then EL (w2n (a - (0x10002C018w + sl))) (TAKE 20248 (DROP 180248 refund_file))
   else if a - (0x10002C000w + sl) <+ 24w then EL (w2n (a - (0x10002C000w + sl))) ^slots
   else 0w:word8``);

val nb_all = thm "sat_all_bm_disjoint_from_text"
  ``!v:word64. v <+ 20248w ==> ~(v + 0x2C018w <+ 163840w)``
  (Cases >> simp [wordsTheory.word_lo_n2w, wordsTheory.word_add_n2w, wordsTheory.dimword_64]);

val bm_sub_text = thm "sat_all_bm_sub_text"
  ``!sl x:word64. (0x10002C018w + sl + x) - (0x100000000w + sl) = x + 0x2C018w``
  WORD_EQ_TAC;

val img_sat_all = thm "sat_mem_all_image" ``!sl:word64. refund_image_mem sl (sat_mem_all sl)``
  (gen_tac >> PURE_REWRITE_TAC [image_def, bytes_in_memory_univ_EL, len_text, len_bm] >> conj_tac >> rpt strip_tac
   >- (rewrite_tac [mem_all_def, wordsTheory.WORD_ADD_SUB2] >>
       simp [wordsTheory.word_lo_n2w, wordsTheory.w2n_n2w, wordsTheory.dimword_64] >>
       show_tac "IMG1")
   >- (rewrite_tac [mem_all_def, wordsTheory.WORD_ADD_SUB2, bm_sub_text] >>
       `n2w i <+ 20248w:word64` by simp [wordsTheory.word_lo_n2w, wordsTheory.dimword_64] >>
       `~(n2w i + 0x2C018w <+ 163840w:word64)` by (match_mp_tac nb_all >> first_assum ACCEPT_TAC) >>
       asm_rewrite_tac [] >>
       simp [wordsTheory.word_lo_n2w, wordsTheory.w2n_n2w, wordsTheory.dimword_64] >>
       show_tac "IMG2"));

fun slot_thm name off v =
  thm name ``!sl:word64. mem_dword (sat_mem_all sl) (sl + ^(w64 (0x10002C000 + off))) = ^(w64 v)``
  (gen_tac >> rewrite_tac [mem_dword_def, mem_all_def] >>
   `!k:word64. (sl + ^(w64 (0x10002C000 + off)) + k) - (0x100000000w + sl) = ^(w64 (0x2C000 + off)) + k` by WORD_EQ_TAC >>
   `!k:word64. (sl + ^(w64 (0x10002C000 + off)) + k) - (0x10002C018w + sl) = ^(w64 (0x2C000 + off)) + k - 0x2C018w` by WORD_EQ_TAC >>
   `!k:word64. (sl + ^(w64 (0x10002C000 + off)) + k) - (0x10002C000w + sl) = ^(w64 off) + k` by WORD_EQ_TAC >>
   `((sl + ^(w64 (0x10002C000 + off))) - (0x100000000w + sl) = ^(w64 (0x2C000 + off))) /\
    ((sl + ^(w64 (0x10002C000 + off))) - (0x10002C018w + sl) = ^(w64 (0x2C000 + off)) - 0x2C018w) /\
    ((sl + ^(w64 (0x10002C000 + off))) - (0x10002C000w + sl) = ^(w64 off))` by WORD_EQ_TAC >>
   asm_rewrite_tac [] >> EVAL_TAC);

val sl_slot0 = slot_thm "sat_all_slot_0" 0 h0;
val sl_slot8 = slot_thm "sat_all_slot_8" 8 stk0;
val sl_slot16 = slot_thm "sat_all_slot_16" 16 e0;

val sep_bv = thm "sat_all_separation_arith"
  ``!sl v u:word64. sl <=+ 0xFFFFFFFEFFFCF0CFw /\ v <+ 40w /\ u <+ 200496w ==>
     ^(w64 h0) + v <> 0x100000000w + sl + u``
  (Cases >> Cases >> Cases >>
   simp [wordsTheory.word_ls_n2w, wordsTheory.word_lo_n2w, wordsTheory.word_add_n2w,
         wordsTheory.n2w_11, wordsTheory.dimword_64]);

val sep_all = thm "sat_all_separation"
  ``!sl:word64. slide_ok sl ==> !i j. i < 40 /\ j < 200496 ==> ^(w64 h0) + n2w i <> 0x100000000w + sl + (n2w j : word64)``
  (gen_tac >> rewrite_tac [slide_def] >> strip_tac >> rpt gen_tac >> strip_tac >>
   match_mp_tac sep_bv >> simp [wordsTheory.word_lo_n2w, wordsTheory.dimword_64]);

val s_all = ``\sl:word64. (ARB:arm8_state) with <| MEM := sat_mem_all sl; PC := sl + 0x100004000w;
   PSTATE := (ARB with EL := 0w); exception := NoException;
   SCTLR_EL1 := (ARB with <| E0E := F; SA0 := F |>); TCR_EL1 := (ARB with <| TBI0 := F; TBI1 := F |>) |>``;

val entry_all = thm "refund_entry_pre_sl_all_slides"
  ``!sl:word64. slide_ok sl ==> refund_entry_pre_sl sl (^s_all sl) ^(w64 h0) ^(w64 stk0) ^(w64 e0)``
  (gen_tac >> strip_tac >>
   PURE_REWRITE_TAC [entry_sl_def] >> rpt conj_tac >>
   TRY (first_assum ACCEPT_TAC) >>
   TRY (match_mp_tac sep_all >> first_assum ACCEPT_TAC) >>
   TRY (simp [img_sat_all, sl_slot0, sl_slot8, sl_slot16] >> NO_TAC) >>
   TRY (EVAL_TAC >> NO_TAC) >>
   show_tac "ENTRY_ALL");

val heap_clear_bv = thm "sat_all_heap_clear_arith"
  ``!sl a:word64. sl <=+ 0xFFFFFFFEFFFCF0CFw /\ ^(w64 h0) <=+ a /\ a <+ ^(w64 e0) ==>
     ~(0x100000000w + sl <=+ a /\ a <+ 0x100030F30w + sl)``
  (Cases >> Cases >>
   simp [wordsTheory.word_ls_n2w, wordsTheory.word_lo_n2w, wordsTheory.word_add_n2w, wordsTheory.dimword_64]);

val heap_all = thm "sat_all_heap_premises"
  ``!sl:word64. slide_ok sl ==>
      aligned 3 ^(w64 e0) /\ ^(w64 h0) <=+ ^(w64 e0) /\ 8192w <=+ ^(w64 e0) - ^(w64 h0) /\
      refund_heap_clear_sl sl ^(w64 h0) ^(w64 e0)``
  (gen_tac >> strip_tac >> rpt conj_tac
   >- EVAL_TAC >- EVAL_TAC >- EVAL_TAC
   >- (drule clear_range >> disch_then (fn th => rewrite_tac [th]) >>
       rpt strip_tac >>
       qpat_x_assum `slide_ok sl` (strip_assume_tac o REWRITE_RULE [slide_def]) >>
       mp_tac (SPECL [``sl:word64``, ``a:word64``] heap_clear_bv) >> asm_rewrite_tac []));

val mcT = type_of (hd (List.filter (fn v => fst (dest_var v) = "envmc") (free_vars (concl PROF))));
val env_all = ``\sl:word64. refund_abs_env ((ARB : ^(ty_antiq mcT)) with prog_addresses := refund_mem_dm_sl sl ^(w64 h0) ^(w64 e0))``;

val env_ok_all = thm "sat_all_env_ok_sl"
  ``!sl:word64. (^env_all sl).prog_addresses = refund_mem_dm_sl sl ^(w64 h0) ^(w64 e0) /\
                refund_env_ok_sl sl (^env_all sl)``
  (gen_tac >> simp [env_ok_sl_def, env_def, id_ok, abs_at]);

(* Witness instantiation of ALL 11 premises of refund_profile_a_sl for EVERY permitted slide sl *)
val prof_ante = fst (dest_imp (snd (strip_forall (concl PROF))));
val prof_conc = snd (dest_imp (snd (strip_forall (concl PROF))));
val prof_fvs = free_vars prof_ante;
fun fv n = valOf (List.find (fn v => fst (dest_var v) = n) prof_fvs);
val slv = fv "sl";
val ex_vars = map fv ["s", "h", "stk", "e", "envmc", "fs", "cl"];
val wits = [
  ``^s_all ^slv``, w64 h0, w64 stk0, w64 e0, ``^env_all ^slv``,
  ``sat_fs (explode (sexp_to_string (refund_request charge request original remaining enabled opened candidate amount reason)))``,
  ``[strlit "refund"]``
];
val wit_subst = ListPair.map (fn (v, t) => v |-> t) (ex_vars, wits);

val x4_inst = thm "refund_profile_a_sl_premises_at_witness_all_slides"
  (mk_imp (``slide_ok ^slv``, subst wit_subst prof_ante))
  (strip_tac >>
   drule entry_all >> drule heap_all >> strip_tac >> strip_tac >>
   simp [env_ok_all, sat_fs_wf, sat_fs_std, sat_fs_stdin, sat_cl_wf] >>
   asm_rewrite_tac []);

(* Main X4 Theorem 1: ALL 11 premises of refund_profile_a_sl are simultaneously satisfiable
   for EVERY permitted slide sl and EVERY refund request! *)
val x4_goal = mk_imp (``slide_ok ^slv``, list_mk_exists (ex_vars, prof_ante));
val x4_main = thm "refund_profile_a_sl_premises_satisfiable_for_all_permitted_slides" x4_goal
  (strip_tac >> map_every exists_tac wits >> match_mp_tac x4_inst >> first_assum ACCEPT_TAC);

(* Main X4 Theorem 2: Consequence — for EVERY permitted slide sl and EVERY refund request,
   the full conclusion of refund_profile_a_sl holds for the constructed model state! *)
val prof_inst = INST wit_subst (SPEC_ALL PROF);
val x4_conc_inst = IMP_TRANS x4_inst prof_inst;
val x4_conc_goal = mk_imp (``slide_ok ^slv``, list_mk_exists (ex_vars, prof_conc));
val x4_conc = thm "refund_profile_a_sl_conclusion_for_all_permitted_slides" x4_conc_goal
  (strip_tac >> map_every exists_tac wits >> match_mp_tac x4_conc_inst >> first_assum ACCEPT_TAC);

(* Negative controls proved in HOL4: unaligned and wrapping slides are impossible *)
val neg1 = thm "neg_unaligned_slide_unsatisfiable"
  ``~slide_ok 0x800w /\ !s h stk e. ~refund_entry_pre_sl 0x800w s h stk e``
  (simp [entry_sl_def, slide_ex]);

val neg2 = thm "neg_wrapping_slide_unsatisfiable"
  ``~slide_ok 0xFFFFFFFEFFFF0000w /\ !s h stk e. ~refund_entry_pre_sl 0xFFFFFFFEFFFF0000w s h stk e``
  (simp [entry_sl_def, slide_ex]);

val _ = if null (!failed) then () else raise Fail ("failed: " ^ String.concatWith " " (rev (!failed)));
val _ = List.app (fn (n, th) => tags n th) (DB.theorems "forge_refundAllSlidesSat" @ DB.definitions "forge_refundAllSlidesSat");
val closure = "forge_refundAllSlidesSat" :: Theory.ancestry "forge_refundAllSlidesSat";
val axs = List.concat (map (fn n => map (fn (a, _) => n ^ "." ^ a) (DB.axioms n)) closure);
val _ = List.app (fn a => pr ("CLOSURE_AXIOM " ^ a)) axs;
val _ = if length axs = 4 andalso List.all (fn a => String.isPrefix "bool." a) axs
        then pr "CONTROL_OK closure axioms are exactly the four of bool"
        else raise Fail "unexpected closure axioms";
val _ = pr ("STORED_THEOREMS " ^ Int.toString (length (DB.theorems "forge_refundAllSlidesSat")));
val _ = export_theory ();
val _ = pr "EXACT_COMPLETE";
val _ = OS.Process.exit OS.Process.success;
