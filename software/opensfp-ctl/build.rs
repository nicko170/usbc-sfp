// Build script: (1) derives PROTO_VERSION from firmware/rp2040/src/mgmt_proto.h, so the CLI never
// hard-codes it; (2) compiles tests/vectors/gen_vectors.c against the firmware headers and runs it,
// writing C struct layouts to OUT_DIR/vectors.txt for the layout tests. No C compiler -> warning,
// and the vector tests print a SKIP reason.
use std::{env, fs, path::PathBuf, process::Command};

fn main() {
    let root = PathBuf::from(env::var("CARGO_MANIFEST_DIR").unwrap());
    let out = PathBuf::from(env::var("OUT_DIR").unwrap());
    let fw = root.join("../../firmware/rp2040/src");
    let hdr = fw.join("mgmt_proto.h");
    println!("cargo:rerun-if-changed={}", hdr.display());
    println!("cargo:rerun-if-changed={}", fw.join("frame.h").display());
    println!("cargo:rerun-if-changed=tests/vectors/gen_vectors.c");

    let text = fs::read_to_string(&hdr).expect("cannot read firmware mgmt_proto.h");
    let ver = text
        .lines()
        .find_map(|l| {
            let mut it = l.split_whitespace();
            (it.next() == Some("#define") && it.next() == Some("MGMT_PROTO_VERSION"))
                .then(|| it.next().unwrap().trim_end_matches(|c| c == 'u' || c == 'U').to_string())
        })
        .expect("MGMT_PROTO_VERSION not found in mgmt_proto.h");
    fs::write(out.join("proto_version.rs"), format!("pub const PROTO_VERSION: u16 = {ver};\n")).unwrap();

    let exe = out.join("gen_vectors");
    let cc = env::var("CC").unwrap_or_else(|_| "cc".into());
    let ok = Command::new(&cc)
        .args(["-std=c11", "-Wall", "-o"])
        .arg(&exe)
        .arg(root.join("tests/vectors/gen_vectors.c"))
        .arg(fw.join("frame.c"))
        .arg(fw.join("crc32.c"))
        .arg(format!("-I{}", fw.display()))
        .status()
        .map(|s| s.success())
        .unwrap_or(false);
    let vec_path = out.join("vectors.txt");
    if ok {
        let o = Command::new(&exe).output().expect("run gen_vectors");
        assert!(o.status.success());
        fs::write(&vec_path, o.stdout).unwrap();
    } else {
        println!("cargo:warning=no working C compiler ({cc}); C layout vector tests will be skipped");
        let _ = fs::remove_file(&vec_path);
    }
}
