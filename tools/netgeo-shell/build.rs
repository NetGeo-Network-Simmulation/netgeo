fn main() {
    #[cfg(windows)]
    {
        let cfg = std::fs::read_to_string("../../backend/app/core/config.py").expect("config.py");
        let version = cfg
            .lines()
            .find_map(|l| l.strip_prefix("APP_VERSION = \"")?.split('"').next().map(str::to_owned))
            .expect("APP_VERSION");
        println!("cargo:rerun-if-changed=../../backend/app/core/config.py");
        // SignPath needs the same product name/version on every signed binary (see netgeo.spec).
        winresource::WindowsResource::new()
            .set_icon("../../packaging/icons/netgeo.ico")
            .set("ProductName", "NetGeo")
            .set("FileDescription", "NetGeo")
            .set("CompanyName", "NetGeo project")
            .set("LegalCopyright", "Apache-2.0")
            .set("OriginalFilename", "netgeo-shell.exe")
            .set("ProductVersion", &version)
            .set("FileVersion", &version)
            .compile()
            .expect("resource");
    }
}
