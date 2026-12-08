#define AppVersion "0.1.0"
#ifndef PackageDirectory
  #define PackageDirectory "..\dist\GazeMouse"
#endif

// Measure this payload, not a hard-coded install path or a Windows policy setting.
#define PackageRelativePath ""
#define MaxPackageFileSuffix 0
#define MaxPackageDirectorySuffix 0
#define MeasurePackageEntry(str Relative, int Handle, str Name = "") \
  Name = FindGetFileName(Handle), \
  (Name == "." || Name == "..") ? 0 : \
  DirExists(AddBackslash(PackageDirectory) + Relative + Name) ? \
    (MaxPackageDirectorySuffix = Max(MaxPackageDirectorySuffix, Len(Relative + Name) + 1), \
     PackageRelativePath = Relative + Name + "\", MeasurePackagePaths) : \
    (MaxPackageFileSuffix = Max(MaxPackageFileSuffix, Len(Relative + Name) + 1))
#sub MeasurePackagePaths
  #define private Relative PackageRelativePath
  #define private Handle
  #define private Found
  #for {Handle = Found = FindFirst(AddBackslash(PackageDirectory) + Relative + "*", faAnyFile); Found; Found = FindNext(Handle)} MeasurePackageEntry(Relative, Handle)
  #if Handle
    #expr FindClose(Handle)
  #endif
#endsub
#expr MeasurePackagePaths

[Setup]
AppId={{E73071C6-152F-4A7B-885F-7448677A4DDA}
AppName=Gaze Mouse Preview
AppVersion={#AppVersion}
DefaultDirName={localappdata}\Programs\GazeMouse
DefaultGroupName=Gaze Mouse
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist\installer
OutputBaseFilename=GazeMouse-Setup-{#AppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
UninstallDisplayIcon={app}\GazeMouse.exe
[Files]
Source: "{#PackageDirectory}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
[Icons]
Name: "{group}\Gaze Mouse"; Filename: "{app}\GazeMouse.exe"
Name: "{group}\Gaze Mouse Preview (no input)"; Filename: "{app}\GazeMouse.exe"; Parameters: "--preview"
[Run]
Filename: "{app}\GazeMouse.exe"; Description: "Open Gaze Mouse in preview mode"; Parameters: "--preview"; Flags: nowait postinstall skipifsilent unchecked

[Code]
function InstallPathError(const Directory: String): String;
begin
  Result := '';
  if (Length(RemoveBackslashUnlessRoot(Directory)) + {#MaxPackageFileSuffix} >= 260) or
     (Length(RemoveBackslashUnlessRoot(Directory)) + {#MaxPackageDirectorySuffix} > 248) then
    Result := 'The installation path is too long for this preview. Choose a shorter folder, such as the default location. Windows settings do not need to be changed.';
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := InstallPathError(ExpandConstant('{app}'));
end;
