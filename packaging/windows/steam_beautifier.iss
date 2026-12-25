#define VersionLine FileRead(FileOpen("..\..\src\version.py"))
#define AppVersion Copy(VersionLine, Pos('"', VersionLine) + 1, RPos('"', VersionLine) - Pos('"', VersionLine) - 1)

[Setup]
AppId={{3a7441d1-22be-49f6-b612-b34b2b8bae26}}
AppName=Steam Beautifier
AppVersion={#AppVersion}
UsePreviousAppDir=yes
DirExistsWarning=no
; Without administrator rights, so that the app can update itself in its folder
PrivilegesRequired=lowest
DefaultDirName={autopf}\Steam Beautifier
DefaultGroupName=Steam Beautifier
OutputDir=Output
OutputBaseFilename=Setup_SteamBeautifier
SetupIconFile=..\..\assets\steam_beautifier.ico
Compression=lzma
SolidCompression=yes
UninstallDisplayIcon={app}\steam_beautifier.exe
AllowNoIcons=yes
AlwaysRestart=no

[Files]
Source: "..\..\dist\steam_beautifier.exe"; DestDir: "{app}"
Source: "..\..\dist\steam_beautifier_config.exe"; DestDir: "{app}"

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop icon"; GroupDescription: "Additional icons:"; Flags: unchecked

[Icons]
Name: "{group}\Steam Beautifier"; Filename: "{app}\steam_beautifier.exe";
Name: "{group}\Steam Beautifier Configuration"; Filename: "{app}\steam_beautifier_config.exe";
Name: "{userdesktop}\Steam Beautifier"; Filename: "{app}\steam_beautifier.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\steam_beautifier.exe"; Flags: postinstall runascurrentuser skipifsilent

[Code]
function InitializeSetup(): Boolean;
begin
  // Versions up to 1.2.3 were installed for all users. This setup can't replace those, so there would be two copies
  Result := not RegKeyExists(HKLM32, 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{3a7441d1-22be-49f6-b612-b34b2b8bae26}}_is1');
  if not Result then
    SuppressibleMsgBox('An older version of Steam Beautifier is installed for all users. Please uninstall it in the Windows settings (Apps > Installed apps) first, and then run this setup again. Your settings are kept.', mbError, MB_OK, IDOK);
end;

[UninstallDelete]
Type: filesandordirs; Name: "{app}"
Type: files; Name: "{userappdata}\Microsoft\Windows\Start Menu\Programs\Startup\SteamBeautifier.lnk"
