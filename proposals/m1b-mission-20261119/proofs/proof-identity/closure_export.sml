(* Link V4: Linear-time full transitive definition, ancestry, tag, and axiom closure exporter for HOL4.
   Load AFTER dat_guard.sml and all target theory .sig/.sml files.
   Environment variables:
     FORGE_THY          target theory name (e.g. forge_refundSlideProfileA)
     FORGE_THM          target theorem name (e.g. refund_profile_a_sl)
     FORGE_STOP         either "NON_FORGE" (open every forge_* theory, stop at upstream theories)
                        or a comma-separated list of STOP theory names
     FORGE_CLOSURE_OUT  output path for clean forge.closure-export/1 records *)
open HolKernel boolSyntax;
val _ = Globals.max_print_depth := ~1;
val _ = Globals.show_tags := false;
fun env s = case OS.Process.getEnv s of SOME v => v | NONE => raise Fail ("missing env " ^ s);
val T = env "FORGE_THY";
val N = env "FORGE_THM";
val stop_spec = env "FORGE_STOP";
val out_path = env "FORGE_CLOSURE_OUT";
val stop_list = String.tokens (fn c => c = #",") stop_spec;
fun stopped thy =
  if stop_spec = "NON_FORGE" then not (String.isPrefix "forge_" thy)
  else List.exists (fn s => s = thy) stop_list;

val out = ref ([] : string list);
fun emit fields = out := String.concatWith "\t" fields :: !out;

(* Linear-time buffer writer for canonical de Bruijn types and terms *)
fun cty_buf acc ty =
  if is_vartype ty then ("'" ^ dest_vartype ty) :: acc
  else
    let val {Thy, Tyop, Args} = dest_thy_type ty
        val acc1 = ("(" ^ Thy ^ "$" ^ Tyop) :: acc
        val acc2 = List.foldl (fn (a, b) => cty_buf (" " :: b) a) acc1 Args
    in ")" :: acc2 end;
fun cty ty = String.concat (rev (cty_buf [] ty));

fun index v [] _ = NONE
  | index v (x :: xs) i = if Term.term_eq v x then SOME i else index v xs (i + 1);

(* Stream canonical de Bruijn AST directly to a callback (O(N), zero quadratic concat). *)
fun stream_ty write ty =
  if is_vartype ty then (write "'"; write (dest_vartype ty))
  else
    let val {Thy, Tyop, Args} = dest_thy_type ty
    in write "("; write Thy; write "$"; write Tyop;
       List.app (fn a => (write " "; stream_ty write a)) Args;
       write ")"
    end;

fun stream_tm write bound tm =
  case dest_term tm of
      VAR (n, ty) =>
        (case index tm bound 0 of
             SOME i => (write "(b "; write (Int.toString i); write ")")
           | NONE => (write "(v "; write n; write " "; stream_ty write ty; write ")"))
    | CONST _ =>
        let val {Thy, Name, Ty} = dest_thy_const tm
        in write "(c "; write Thy; write "$"; write Name; write " "; stream_ty write Ty; write ")" end
    | COMB (f, x) =>
        (write "(a "; stream_tm write bound f; write " "; stream_tm write bound x; write ")")
    | LAMB (v, b) =>
        (write "(l "; stream_ty write (type_of v); write " "; stream_tm write (v :: bound) b; write ")");

val LARGE_THRESHOLD = 4000;
fun tm_size_capped cap tm =
  let fun go n t =
        if n > cap then n
        else case dest_term t of
                 COMB (f, x) => go (go (n + 1) f) x
               | LAMB (_, b) => go (n + 1) b
               | _ => n + 1
  in go 0 tm end;

fun canon_tm_str tm =
  if tm_size_capped LARGE_THRESHOLD tm <= LARGE_THRESHOLD then
    let val buf = ref ([] : string list)
        fun w s = buf := s :: !buf
    in stream_tm w [] tm; String.concat (rev (!buf)) end
  else
    let val tmp = out_path ^ ".tmp_def"
        val os = TextIO.openOut tmp
        val nodes = ref 0
        fun w s = (nodes := !nodes + 1; TextIO.output (os, s))
        val _ = stream_tm w [] tm
        val _ = TextIO.closeOut os
        val h = SHA1.sha1_file {filename = tmp}
        val _ = OS.FileSys.remove tmp handle _ => ()
    in "(CANON_SHA1 " ^ h ^ " " ^ Int.toString (!nodes) ^ ")" end;

fun canon_thm th = String.concatWith " " (canon_tm_str (concl th) :: map canon_tm_str (hyp th));

fun tagrec name th =
  let val (ors, _) = Tag.dest_tag (Thm.tag th)
  in emit ["THM_TAG", name, String.concatWith "," (Listsort.sort String.compare ors),
           Int.toString (length (hyp th))] end;

(* Fast deduplicated sets using Symtab for O(log N) lookups *)
val seen_c = ref (Symtab.empty : unit Symtab.table);
val seen_t = ref (Symtab.empty : unit Symtab.table);
val seen_d = ref (Symtab.empty : unit Symtab.table);

(* Pre-index DB.definitions per forge_* theory once so lookup is O(1) *)
val def_cache = ref (Symtab.empty : (string * thm) list Symtab.table);
fun defs_of thy =
  case Symtab.lookup (!def_cache) thy of
      SOME ds => ds
    | NONE =>
        let val ds = Listsort.sort (fn ((a, _), (b, _)) => String.compare (a, b)) (DB.definitions thy)
        in def_cache := Symtab.update (thy, ds) (!def_cache); ds end;

(* Linear-time walk of a term collecting distinct constants and type operators without find_terms *)
fun collect_ty ty (ts : unit Symtab.table ref) (ty_out : (string * string) list ref) =
  if is_vartype ty then ()
  else
    let val {Thy, Tyop, Args} = dest_thy_type ty
        val k = Thy ^ "$" ^ Tyop
    in (case Symtab.lookup (!ts) k of
            SOME () => ()
          | NONE => (ts := Symtab.update (k, ()) (!ts); ty_out := (Thy, Tyop) :: !ty_out));
       List.app (fn a => collect_ty a ts ty_out) Args
    end;

fun collect_tm tm =
  let val cs = ref (Symtab.empty : unit Symtab.table)
      val ts = ref (Symtab.empty : unit Symtab.table)
      val c_out = ref ([] : {Thy: string, Name: string, Ty: hol_type} list)
      val t_out = ref ([] : (string * string) list)
      fun walk t =
        (collect_ty (type_of t) ts t_out;
         case dest_term t of
             CONST _ =>
               let val info as {Thy, Name, ...} = dest_thy_const t
                   val k = Thy ^ "$" ^ Name
               in case Symtab.lookup (!cs) k of
                      SOME () => ()
                    | NONE => (cs := Symtab.update (k, ()) (!cs); c_out := info :: !c_out)
               end
           | COMB (f, x) => (walk f; walk x)
           | LAMB (v, b) => (collect_ty (type_of v) ts t_out; walk b)
           | VAR _ => ())
  in walk tm; (!c_out, !t_out) end;

fun mentions_fast thy name tm =
  let exception Found
      fun walk t =
        case dest_term t of
            CONST _ =>
              let val {Thy, Name, ...} = dest_thy_const t
              in if Thy = thy andalso Name = name then raise Found else () end
          | COMB (f, x) => (walk f; walk x)
          | LAMB (_, b) => walk b
          | VAR _ => ()
  in (walk tm; false) handle Found => true end;

(* Note: for huge byte-array definitions (e.g. refund_file_def, code_def), only check LHS of eq when
   matching definitions, since definitions have the form `const ... = rhs`! Still fall back to full walk
   for small definitions. *)
fun def_mentions thy name dth =
  let val c = concl dth
      val lhs_tm = lhs (snd (strip_forall c)) handle _ => c
  in if mentions_fast thy name lhs_tm then true
     else if tm_size_capped LARGE_THRESHOLD c <= LARGE_THRESHOLD then mentions_fast thy name c
     else false
  end;

val th = DB.fetch T N;
val _ = emit ["TARGET", T, N];
val _ = emit ["STATEMENT", canon_thm th];
val _ = emit ["STATEMENT_TEXT", String.toString (Parse.thm_to_string th)];
val _ = tagrec (T ^ "." ^ N) th;

fun visit_def (dthy, dname, dth) =
  let val dk = dthy ^ "." ^ dname
  in case Symtab.lookup (!seen_d) dk of
         SOME () => ()
       | NONE =>
           (seen_d := Symtab.update (dk, ()) (!seen_d);
            emit ["DEF", dk, canon_thm dth];
            tagrec dk dth;
            visit_tm (concl dth))
  end
and visit_const {Thy, Name, Ty} =
  let val ck = Thy ^ "$" ^ Name
  in case Symtab.lookup (!seen_c) ck of
         SOME () => ()
       | NONE =>
           (seen_c := Symtab.update (ck, ()) (!seen_c);
            if stopped Thy then emit ["CONST", ck, cty Ty, "STOP"]
            else
              let val defs = List.filter (fn (_, d) => def_mentions Thy Name d) (defs_of Thy)
              in if null defs then emit ["CONST", ck, cty Ty, "NODEF"]
                 else (List.app (fn (dn, _) => emit ["CONST", ck, cty Ty, "DEF " ^ Thy ^ "." ^ dn]) defs;
                       List.app (fn (dn, d) => visit_def (Thy, dn, d)) defs)
              end)
  end
and visit_type (thy, tyop) =
  let val tk = thy ^ "$" ^ tyop
  in case Symtab.lookup (!seen_t) tk of
         SOME () => ()
       | NONE =>
           (seen_t := Symtab.update (tk, ()) (!seen_t);
            if stopped thy then emit ["TYPE", tk, "STOP"]
            else case List.find (fn (n, _) => n = tyop ^ "_TY_DEF") (defs_of thy) of
                     SOME (n, d) => (emit ["TYPE", tk, "DEF " ^ thy ^ "." ^ n]; visit_def (thy, n, d))
                   | NONE => emit ["TYPE", tk, "NODEF"])
  end
and visit_tm tm =
  let val (cs, ts) = collect_tm tm
  in List.app visit_const cs; List.app visit_type ts end;

val _ = List.app visit_tm (concl th :: hyp th);

val closure = T :: Theory.ancestry T;
val _ = List.app (fn n =>
          emit ["ANCESTOR", n, Theory.hash n,
                String.concatWith "," (Listsort.sort String.compare (Theory.parents n))]) closure;

val _ = List.app (fn n => List.app (fn (a, ax) => emit ["AXIOM", n ^ "." ^ a, canon_tm_str (concl ax)]) (DB.axioms n)) closure;

val _ = List.app (fn (t, _, h, p) => emit ["LOADED_DAT", t, h, p]) (rev (!forge_dat_log));

val body = Listsort.sort String.compare (!out);
val lines = ("FORMAT\tforge.closure-export/1") :: body;
val os = TextIO.openOut out_path;
val _ = List.app (fn l => TextIO.output (os, l ^ "\n")) lines;
val _ = TextIO.output (os, "END\t" ^ Int.toString (length lines) ^ "\n");
val _ = TextIO.closeOut os;
val _ = print ("CLOSURE_EXPORT_COMPLETE records=" ^ Int.toString (length lines) ^
               " ancestors=" ^ Int.toString (length closure) ^
               " defs=" ^ Int.toString (length (Symtab.keys (!seen_d))) ^
               " loaded_dats=" ^ Int.toString (length (!forge_dat_log)) ^ "\n");
val _ = OS.Process.exit OS.Process.success;
