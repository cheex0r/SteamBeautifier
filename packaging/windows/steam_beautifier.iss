#define VersionLine FileRead(FileOpen("..\..\src\version.py"))
#define AppVersion Copy(VersionLine, Pos('"', VersionLine) + 1, RPos('"', VersionLine) - Pos('"', VersionLine) - 1)

[Setup]
AppId={{3a7441d1-22be-49f6-b612-b34b2b8bae26}}
AppName=Steam Beautifier
AppVersion={#AppVersion}
AppPublisherURL=https://github.com/cheex0r/SteamBeautifier
AppSupportURL=https://github.com/cheex0r/SteamBeautifier/issues
AppUpdatesURL=https://github.com/cheex0r/SteamBeautifier/releases
VersionInfoProductName=Steam Beautifier
VersionInfoDescription=Steam Beautifier Setup
; Only numbers are allowed here, so not the 0.0.0.dev0 of your own builds
#if Pos("dev", AppVersion) == 0
VersionInfoVersion={#AppVersion}
#endif
WizardStyle=modern
UsePreviousAppDir=yes
DirExistsWarning=no
; Also for updates: PrepareToInstall may ask for another folder
DisableDirPage=no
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
; Always replaced: Setup would keep a file that has the same version number, like every build of your own
Source: "..\..\dist\steam_beautifier.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\..\dist\steam_beautifier_config.exe"; DestDir: "{app}"; Flags: ignoreversion

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop icon"; GroupDescription: "Additional icons:"; Flags: unchecked

[Icons]
Name: "{group}\Steam Beautifier"; Filename: "{app}\steam_beautifier.exe";
Name: "{group}\Steam Beautifier Configuration"; Filename: "{app}\steam_beautifier_config.exe";
Name: "{userdesktop}\Steam Beautifier"; Filename: "{app}\steam_beautifier.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\steam_beautifier.exe"; Flags: postinstall runascurrentuser skipifsilent

[Code]
const
  OldVersionKey = 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{3a7441d1-22be-49f6-b612-b34b2b8bae26}}_is1';

var
  DeleteSettings, KeepOldVersion: Boolean;

function GetStartupShortcut(): String;
begin
  Result := ExpandConstant('{userappdata}\Microsoft\Windows\Start Menu\Programs\Startup\SteamBeautifier.lnk');
end;

function HasProcess(Condition: String): Boolean;
var
  Locator, Services: Variant;
begin
  Result := False;
  try
    Locator := CreateOleObject('WbemScripting.SWbemLocator');
    Services := Locator.ConnectServer('.', 'root\cimv2');
    Result := Services.ExecQuery('SELECT ProcessId FROM Win32_Process WHERE ' + Condition).Count > 0;
  except
    Log('Could not list the running programs: ' + GetExceptionMessage);
  end;
end;

// Only looks for the programs in this folder: another copy, or the one of another user, isn't in the way.
// Windows doesn't tell where the programs of other users are, so those are never found
function IsAppRunning(Folder: String): Boolean;
begin
  Folder := AddBackslash(Folder);
  StringChangeEx(Folder, '\', '\\', True);
  Result := HasProcess('ExecutablePath = "' + Folder + 'steam_beautifier.exe" OR ExecutablePath = "' + Folder + 'steam_beautifier_config.exe"');
end;

// All users share the old version, so theirs could be in the way. If it is, the old uninstaller would leave it behind
function IsRunningForOthers(): Boolean;
begin
  Result := HasProcess('ExecutablePath IS NULL AND (Name = "steam_beautifier.exe" OR Name = "steam_beautifier_config.exe")');
end;

// Windows can't replace or delete a program that is running, and Setup can't close these two by itself.
// Returns False if the user gives up
function WaitUntilAppIsClosed(Folder: String): Boolean;
begin
  Result := True;
  while Result and IsAppRunning(Folder) do
    Result := SuppressibleMsgBox('Steam Beautifier or its settings are still open. Please close them, and then choose Retry.', mbError, MB_RETRYCANCEL, IDCANCEL) = IDRETRY;
end;

function GetFileAttributes(FileName: String): Cardinal;
  external 'GetFileAttributesW@kernel32.dll stdcall setuponly';

// False only if the folder doesn't exist. DirExists is also False if Setup isn't allowed to look, for example behind a junction
function MayExist(Folder: String): Boolean;
var
  Error: Integer;
begin
  Result := GetFileAttributes(RemoveBackslashUnlessRoot(Folder)) <> $FFFFFFFF;
  if not Result then
  begin
    Error := DLLGetLastError;
    Result := (Error <> 2) and (Error <> 3);  // ERROR_FILE_NOT_FOUND, ERROR_PATH_NOT_FOUND
  end;
end;

// Also True if Setup can't read the folder
function HasOtherFiles(Folder: String): Boolean;
var
  FindRec: TFindRec;
  Name: String;
begin
  Result := False;
  if FindFirst(AddBackslash(Folder) + '*', FindRec) then
    try
      repeat
        Name := Lowercase(FindRec.Name);
        if (Name <> '.') and (Name <> '..') and (Name <> 'steam_beautifier.exe') and (Name <> 'steam_beautifier_config.exe') and
           (Name <> 'unins000.exe') and (Name <> 'unins000.dat') and (Name <> 'unins000.msg') and
           // If the new version was also installed there, see InstallsInto
           (Name <> 'unins001.exe') and (Name <> 'unins001.dat') and (Name <> 'unins001.msg') then
          Result := True;
      until Result or not FindNext(FindRec);
    finally
      FindClose(FindRec);
    end
  else
    Result := MayExist(Folder);
end;

// Also if the paths differ, for example because of a junction or a short name. HasOtherFiles finds the folders inside.
// If this can't write to the folder, Setup can't install there either
function InstallsInto(OldFolder: String): Boolean;
var
  Folder, TestFile: String;
begin
  Folder := RemoveBackslashUnlessRoot(ExpandConstant('{app}'));
  Result := Pos(Lowercase(AddBackslash(OldFolder)), Lowercase(AddBackslash(Folder))) = 1;
  if Result then
    exit;
  while not DirExists(Folder) and (ExtractFileDir(Folder) <> Folder) do
    Folder := ExtractFileDir(Folder);
  if not DirExists(Folder) then
    exit;
  TestFile := GenerateUniqueName(Folder, '.tmp');
  if SaveStringToFile(TestFile, '', False) then
  begin
    Result := FileExists(AddBackslash(OldFolder) + ExtractFileName(TestFile));
    DeleteFile(TestFile);
  end;
end;

// Versions up to 1.2.3 were installed for all users. This setup can't replace those, so there would be two copies.
// It removes them in CurStepChanged, once the new version is there. This only checks whether that is possible
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  OldFolder: String;
begin
  Result := '';
  KeepOldVersion := False;
  if not WaitUntilAppIsClosed(ExpandConstant('{app}')) then
  begin
    Result := 'Steam Beautifier or its settings are still open. Please close them, and then try again.';
    exit;
  end;
  if not RegKeyExists(HKLM32, OldVersionKey) then
    exit;
  // The old uninstaller deletes this folder with everything in it
  if not RegQueryStringValue(HKLM32, OldVersionKey, 'InstallLocation', OldFolder) or (OldFolder = '') then
    Result := 'An older version of Steam Beautifier is installed for all users. Please uninstall it in the Windows settings (Apps > Installed apps) first, and then run this setup again. Your settings are kept.'
  else if InstallsInto(OldFolder) then
    Result := 'An older version of Steam Beautifier is installed for all users in this folder, and Setup removes it. Please choose another folder for the new version.'
  else if HasOtherFiles(OldFolder) then
    Result := 'An older version of Steam Beautifier is installed for all users in a folder that also has other files or that Setup can''t read: ' + OldFolder + #13#10#13#10 +
      'Its uninstaller deletes everything in this folder. Please move your other files somewhere else, and then run this setup again. If there are none, uninstall the older version in the Windows settings (Apps > Installed apps) first.'
  else if not WaitUntilAppIsClosed(OldFolder) then
    Result := 'Steam Beautifier or its settings are still open. Please close them, and then try again.';
  if Result <> '' then
    exit;
  while not KeepOldVersion and IsRunningForOthers() do
    KeepOldVersion := SuppressibleTaskDialogMsgBox('Steam Beautifier is open for another user of this PC, or as administrator',
      'Setup can only remove the older version, which is installed for all users, if nobody uses it. Please close it there and try again. You can also keep the older version for now, and run this setup again later to remove it.',
      mbError, MB_YESNO, ['&Try again', '&Keep the older version'], 0, IDNO) <> IDYES;
  if not KeepOldVersion and (SuppressibleMsgBox('An older version of Steam Beautifier is installed for all users. Setup removes it after installing the new one, and Windows asks for administrator rights to do that. Your settings are kept.', mbInformation, MB_OKCANCEL, IDOK) <> IDOK) then
    Result := 'The older version of Steam Beautifier has to be removed. Please try again, or uninstall it in the Windows settings (Apps > Installed apps) first. Your settings are kept.';
end;

function RemoveOldVersion(): Boolean;
var
  Uninstaller, OldFolder: String;
  ResultCode, Attempts: Integer;
begin
  Result := False;
  // Checks this again right before everything in the folder is deleted, now that the new files are there
  if not RegQueryStringValue(HKLM32, OldVersionKey, 'InstallLocation', OldFolder) or (OldFolder = '') or HasOtherFiles(OldFolder) or InstallsInto(OldFolder) then
    exit;
  if RegQueryStringValue(HKLM32, OldVersionKey, 'UninstallString', Uninstaller) and
     ShellExec('runas', RemoveQuotes(Uninstaller), '/SILENT /SUPPRESSMSGBOXES /NORESTART', '', SW_SHOWNORMAL, ewWaitUntilTerminated, ResultCode) then
    // The uninstaller continues in a second process for a moment
    for Attempts := 1 to 50 do
    begin
      Result := not RegKeyExists(HKLM32, OldVersionKey);
      if Result then
        exit;
      Sleep(200);
    end;
end;

procedure CreateAppShortcut(Path: String);
begin
  try
    CreateShellLink(Path, 'Shortcut to launch Steam Beautifier', ExpandConstant('{app}\steam_beautifier.exe'), '', '', '', 0, SW_SHOWNORMAL);
  except
    Log('Could not create ' + Path + ': ' + GetExceptionMessage);
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  StartsWithWindows: Boolean;
begin
  if (CurStep <> ssPostInstall) or not RegKeyExists(HKLM32, OldVersionKey) then
    exit;
  StartsWithWindows := FileExists(GetStartupShortcut());
  if KeepOldVersion or not RemoveOldVersion() then
    SuppressibleMsgBox('The new version is installed, but the older one is still there too. Please run this setup again later to remove it. Your settings are kept.', mbError, MB_OK, IDOK);
  // The old uninstaller deletes these shortcuts, also if they belong to the new version
  if StartsWithWindows then
    CreateAppShortcut(GetStartupShortcut());
  if WizardIsTaskSelected('desktopicon') then
    CreateAppShortcut(ExpandConstant('{userdesktop}\Steam Beautifier.lnk'));
end;

function InitializeUninstall(): Boolean;
begin
  Result := UninstallSilent or WaitUntilAppIsClosed(ExpandConstant('{app}'));
end;

// The settings stay unless the user says otherwise, so also when nobody is asked
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  SettingsFolder: String;
begin
  SettingsFolder := ExpandConstant('{userappdata}\Steam Beautifier');
  if (CurUninstallStep = usUninstall) and not UninstallSilent and DirExists(SettingsFolder) then
    DeleteSettings := MsgBox('Do you also want to delete your settings?' + #13#10#13#10 +
      'This deletes your API keys, your cloud sign-in and the copies of images that Steam Beautifier replaced. It does not change the artwork in Steam or in your cloud.' + #13#10#13#10 +
      'Choose No if you want to install Steam Beautifier again later.', mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES;
  if (CurUninstallStep = usPostUninstall) and DeleteSettings and not DelTree(SettingsFolder, True, True, True) then
    MsgBox('Some settings could not be deleted. You can delete this folder yourself:' + #13#10 + SettingsFolder, mbError, MB_OK);
end;

[UninstallDelete]
Type: filesandordirs; Name: "{app}"
Type: files; Name: "{userappdata}\Microsoft\Windows\Start Menu\Programs\Startup\SteamBeautifier.lnk"
