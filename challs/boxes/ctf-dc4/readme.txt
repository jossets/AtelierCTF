# Installer une image Virtualbox en ligne de commande

## Download
wget https://download.vulnhub.com/dc/DC-4.zip
unzip DC-4.zip

## Import
VBoxManage import DC-4.ova
=> VM base folder "/home/yop/VirtualBox VMs"/DC-4
=> 2 pb
 - usb2 nécessite les addon oracle.. on le desactgive
 - net if : a rebinder

## Desactiver USB 2
VBoxManage modifyvm DC-4 --usbehci off
 
 
## Get info de la VM
VBoxManage showvminfo   DC-4
NIC 1:                       MAC: 08002792B7EB, Attachment: Bridged Interface 'Qualcomm Atheros AR8151 PCI-E Gigabit Ethernet Controller (NDIS 6.30)', Cable connected: on, Trace: off (file: none), Type: 82540EM, Reported speed: 0 Mbps, Boot priority: 0, Promisc Policy: deny, Bandwidth group: none

## Get info du host
VBoxManage list bridgedifs
Name:            eno1

## Rebinder le bridge
VBoxManage modifyvm DC-4 --nic1 bridged --bridgeadapter1 eno1

VBoxManage startvm  DC-4 --type headless

VBoxManage snapshot DC-4 take "FreshInstall" --description "DC-4 FreshInstall"

# Kill & restore snapshot & restart
VBoxManage controlvm DC-4  poweroff
VBoxManage snapshot DC-4 restore "FreshInstall"
VBoxManage startvm  DC-4 --type headless


VBoxManage showvminfo DC-4 | grep State

########################
Note: penser à donner acces aux dockers ctf-mitmweb_XXXXX:
docker network connect traefikacme_default ctf-mitmweb_5e7ad265a6644


# Crer à l amano
VBoxManage createvm --name 'DC-4' --ostype "Debian_32" --register --basefolder `pwd`
VBoxManage unregistervm  'DC-4' --delet

	
