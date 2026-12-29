fn main() {
    println!("cargo:rerun-if-changed=framework/app.x");
    println!("cargo:rustc-link-arg=-Tframework/app.x");
    println!("cargo:rustc-link-arg=--emit-relocs");
    println!("cargo:rustc-link-arg=--nmagic");
}
