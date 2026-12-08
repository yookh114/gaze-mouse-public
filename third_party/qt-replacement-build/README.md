# Qt replacement build: header preparation

These are review inputs for the Qt 6.11.2 replacement trial. They are not an app,
installer, complete corresponding-source kit, or release-acceptance certificate.
The installed Gaze Mouse app is unchanged.

OpenSSL 3.5.9 source was checked against its official release SHA256 and GitHub
asset size. Vulkan-Headers v1.4.365 was resolved to the commit in manifest.json;
its archive hash is a local integrity value, not a published signature/checksum.
The original archives remain unchanged in the local review folder.

The pinned Vulkan archive's LICENSE.md, Apache-2.0 and MIT texts are also
preserved verbatim as LICENSE-Vulkan-Headers.txt, LICENSE-Vulkan-Apache-2.0.txt
and LICENSE-Vulkan-MIT.txt. Their archive members and byte hashes are recorded
in manifest.json. Retain these and the OpenSSL text with the replacement trial;
this input inventory does not establish a complete native dependency audit.

## Scope of the OpenSSL preparation

The existing MSYS Perl could not use the Windows Nmake-path checker. For this
header-only workflow, Configure's upstream CONFIGURE_INSIST=1 opt-in was used with
VC-WIN64A, no-asm and no-tests. The generated Nmake file was not used. This does
not verify a complete Windows OpenSSL binary build.

The two recorded patches quote library paths using Perl's standard Data::Dumper,
so the project directory's apostrophe does not become Perl syntax. They change
path serialization, not OpenSSL algorithms. They derive from OpenSSL source;
its Apache-2.0 license is preserved as LICENSE-OpenSSL.txt.

To reproduce: apply the patches to the pinned source, run Configure using the
above process-local setting, copy its include tree into a fresh staging folder,
and generate every include/openssl/*.h.in with the official generator:

```text
perl -I. -Mconfigdata util/dofile.pl -o GazeMouse-header-preparation <template>
```

Write stdout as bytes to the corresponding .h in the staged include tree. Do not
overwrite the original archive. Compile compile-check.cpp with MSVC x64, /c,
/std:c++17 and /I<staged-include>. This is a compile-only check; it does not run a
program, link OpenSSL, use the network or access the camera. The exact checked
source is included here. It checks the Windows x64 platform, version and DTLS.

Qt must use that include directory, the pinned Vulkan include directory,
INPUT_openssl=runtime, FEATURE_openssl=ON, FEATURE_openssl_runtime=ON,
FEATURE_openssl_hash=OFF, FEATURE_dtls=ON and FEATURE_vulkan=ON. All four required
features were confirmed enabled after configuration. Rebuilding, import checks,
actual module loading and camera-free execution are separate gates. Their
completion must be established from the current trial receipts.

[Current replacement results](../../docs/LIBRARY-REPLACEMENT.md)
