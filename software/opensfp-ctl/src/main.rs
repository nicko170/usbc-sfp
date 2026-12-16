//! OpenSFP-USB rev2 host control utility.
use opensfp_ctl::cmds;

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    match cmds::run(&args) {
        Ok(out) => {
            if !out.is_empty() {
                println!("{out}");
            }
        }
        Err(e) => {
            eprintln!("error: {e}");
            std::process::exit(1);
        }
    }
}
