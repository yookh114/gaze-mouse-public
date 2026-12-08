#define AppVersion "0.1.0"
#ifndef ProtectionDirectory
  #error Specify ProtectionDirectory: the separately built, reviewed protection payload
#endif
#if !FileExists(AddBackslash(ProtectionDirectory) + "GazeMouse-Protection.exe")
  #error Missing GazeMouse-Protection.exe
#endif

// Separate optional administrator install. The ordinary GUI installer stays lowest.
[Setup]
AppId={{C5DE721B-1C15-41C2-9261-81BA9F804C05}
AppName=Gaze Mouse Camera Protection Preview
AppVersion={#AppVersion}
DefaultDirName={autopf}\GazeMouse\Protection
DisableDirPage=yes
DisableProgramGroupPage=yes
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist\protection-installer
OutputBaseFilename=GazeMouse-CameraProtection-{#AppVersion}-Preview
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=no
RestartApplications=no
SetupLogging=no

[Dirs]
Name: "{app}"; Permissions: admins-full system-full users-readexec
// Never discard recovery evidence as an uninstall side effect.
Name: "{app}\..\CameraState"; Permissions: admins-full system-full users-readexec; Flags: uninsneveruninstall

[Files]
Source: "{#ProtectionDirectory}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

// Deliberately no Run, Icons, Tasks, service, driver, or startup registration.
[Code]
function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
  if CompareText(RemoveBackslashUnlessRoot(ExpandConstant('{app}')),
                 ExpandConstant('{autopf}\GazeMouse\Protection')) <> 0 then
    Result := 'Camera protection requires its fixed Program Files location.'
  else if DirExists(ExpandConstant('{app}')) then
    Result := 'An existing protection directory needs an explicit reviewed upgrade. It will not be overwritten.';
end;
