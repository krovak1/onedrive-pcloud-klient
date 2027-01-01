package main
import ("os";"os/exec";"path/filepath")
func main(){
 exe,err:=os.Executable(); if err!=nil {panic(err)}
 dir:=filepath.Dir(exe)
 args:=append([]string{filepath.Join(dir,"src","gdrive-klient.py")},os.Args[1:]...)
 cmd:=exec.Command(filepath.Join(dir,"runtime","pythonw.exe"),args...)
 cmd.Dir=dir
 if err=cmd.Run();err!=nil{
  file:=filepath.Join(os.TempDir(),"gdrive-klient-start.txt")
  os.WriteFile(file,[]byte("Spuštění selhalo. Spusťte diagnostika.cmd. "+err.Error()),0600)
  exec.Command("notepad.exe",file).Start()
 }
}
