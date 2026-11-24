(* Link V3/V4: Load-time .dat SHA-1 guard for HOL4.
   Load this file FIRST on the hol command line, BEFORE any Theory.sml file.
   Hooks TheoryReader.load_thydata_fn so every .dat file read from disk is SHA-1 hashed
   and checked against the hash recorded in its .sml file before HOL accepts it. *)
val forge_dat_log : (string * string * string * string) list ref = ref [];
local
  val inner = !TheoryReader.load_thydata_fn
  fun resolve_dat p =
    if OS.FileSys.access (p, [OS.FileSys.A_READ]) then p
    else
      let val {dir, file} = OS.Path.splitDirFile p
          val alt = OS.Path.concat (OS.Path.concat (dir, ".hol/objs"), file)
      in if OS.FileSys.access (alt, [OS.FileSys.A_READ]) then alt else p end
in
  val _ = TheoryReader.load_thydata_fn :=
    (fn (r as {thyname, path, hash}) =>
       let val real_path = resolve_dat path
           val h = SHA1.sha1_file {filename = real_path}
       in forge_dat_log := (thyname, hash, h, real_path) :: !forge_dat_log;
          if h = hash then inner r
          else (TextIO.output (TextIO.stdErr,
                  "FORGE_DAT_HASH_MISMATCH " ^ thyname ^ " " ^ real_path ^
                  " sml=" ^ hash ^ " file=" ^ h ^ "\n");
                TextIO.flushOut TextIO.stdErr;
                raise Fail ("FORGE_DAT_HASH_MISMATCH " ^ thyname ^ " " ^ real_path ^
                            " sml=" ^ hash ^ " file=" ^ h))
       end)
end;
