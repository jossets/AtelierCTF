# Installer une image Virtualbox en ligne de commande

## Download
wget https://download.vulnhub.com/mrrobot/mrRobot.ova


## Import
VBoxManage import --vsys 0  --vmname mrrobot_b --settingsfile "/home/yop/VirtualBox VMs/mrRobot/mrrobot_b.vbox"  mrRobot.ova


VBoxManage startvm  mrrobot_b --type headless

VBoxManage snapshot mrrobot_b take "FreshInstall" --description "mrRobot FreshInstall"

# Kill & restore snapshot & restart
VBoxManage controlvm mrRobot  poweroff
VBoxManage snapshot mrRobot restore "FreshInstall"
VBoxManage startvm  mrRobot --type headless


VBoxManage showvminfo mrRobot | grep State
VBoxManage showvminfo mrRobot
########################
Note: penser à donner acces aux dockers ctf-mitmweb_XXXXX:
docker network connect traefikacme_default ctf-mitmweb_5e7ad265a6644


# Crer à l amano
VBoxManage createvm --name 'mrRobot' --ostype "Debian_32" --register --basefolder `pwd`
VBoxManage unregistervm  'mrRobot' --delete

	
#### Changer le host name
Trouver l'id du disk
VBoxManage showvminfo mrRobot
Mount le disk dans un vagrant
vmdkfile = '/home/yop/VirtualBox VMs/mrRobot/Snapshots/{9abd61ae-970c-4f38-aa3e-17f65ddb3ff2}.vmdk'
Vagrant.configure("2") do |config|
  config.vm.box = "ubuntu/bionic64"
  config.vm.hostname = "hackoutweb"
  #config.vm.network "forwarded_port", guest: 22, host: 5691
  config.vm.provider "virtualbox" do |vb|
    vb.name = "hackout_web"
    vb.memory = 2000
    vb.cpus = 2
    vb.customize ['storageattach', :id, '--storagectl', 'SCSI', '--port', 2, '--device', 0, '--type', 'hdd', '--medium', vmdkfile]
  end
end
VBoxManage controlvm raven2  mrRobot
vagrant up
vagrant ssh
sudo mkdir /media/disk
sudo mount /dev/sdc1 /media/disk
sudo vi  /media/disk/etc/hostname
sudo umount  /media/disk
exit
vagrant halt
VBoxManage startvm  mrrobot_b --type headless
VBoxManage snapshot mrRobot take "FreshInstall2" --description "mrRobot changed hostname"
VBoxManage snapshot mrRobot take "FreshInstall" --description "mrRobot FreshInstall"

mrrobot_b
 
VBoxManage modifyvm $boxname --uart1 0x3F8 4 --uartmode1 server /tmp/serial_$boxname

VBoxManage modifyvm fristileaks --uart1 0x3F8 4 --uartmode1 server /tmp/serial_fristileaks
VBoxManage controlvm fristileaks  poweroff
VBoxManage startvm fristileaks --type headless
vboxmanage showvminfo fristileaks
