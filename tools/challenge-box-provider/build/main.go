package main

import (
	"context"
	"errors"
	"flag"
	"fmt"
	"io/ioutil"
	"io"
	"log"
	"net/http"
	"strconv"
	"strings"
	"time"

	"os"
	"crypto/sha256"
	"encoding/json"
	//"encoding/base64"
	//"io/ioutil"

	"github.com/docker/docker/api/types"
	"github.com/docker/docker/api/types/container"
	"github.com/docker/docker/api/types/network"
	"github.com/docker/docker/api/types/filters"
	"github.com/docker/docker/api/types/image"
	"github.com/docker/docker/client"


	// Fix: mv ~/go_workspace//src/github.com/docker/docker/vendor/github.com/docker/go-connections/{nat,nat.old}

	bolt "go.etcd.io/bbolt"
)

type Challenge struct {
	Id          string
	Image       string
	Port        string
	TraefikPort string
	Duration    string
}

/*
type Challenges struct {
    challenges []Challenge `json:"challenges"`
}
*/
var (
	requestId                  int
	ufwProxyPort               int
	challengeBoxDockerImage    string
	challengeBoxDockerPort     int
	challengeBoxDockerLifespan int
	httpServerListener         string

	db           *bolt.DB
	dockerClient *client.Client
	ctx          = context.Background()
	challenges   []Challenge

	net_1 int
	net_2 int

	secret string
	xtermcxpolicy string
	dockerimagepullpolicy string 
	connectBoxesOnlytoUserNet bool
)

const CONST_USER_NET_DURATION = 3600

func init() {
	// Set program flags
	flag.IntVar(&ufwProxyPort, "ufwport", 0, "Activate firewall thanks ufw proxy")
	flag.StringVar(&challengeBoxDockerImage, "image", "ubuntu", "Docker image")
	flag.IntVar(&challengeBoxDockerPort, "port", 22, "Container exposed port to dynamically map on the host")
	flag.IntVar(&challengeBoxDockerLifespan, "life", 60, "Challenge lifetime before the box closes")
	flag.StringVar(&httpServerListener, "listen", "0.0.0.0:8080", "Address:Port the http server will bind to")

	// Env variables
	secret = strings.TrimSpace(os.Getenv("CTF_CHALLPROVIDER_PASSWORD"))
	fmt.Println("Secret: "+secret)

	xtermcxpolicy = strings.TrimSpace(os.Getenv("CTF_XTERM_CX_POLICY"))
	fmt.Println("XTerm cx policy: "+xtermcxpolicy)

	dockerimagepullpolicy = strings.TrimSpace(os.Getenv("CTF_DOCKER_IMAGE_PULL_POLICY")) 
	fmt.Println("Docker image pull policy: "+dockerimagepullpolicy)

	connectBoxesOnlytoUserNet = (strings.ToLower(strings.TrimSpace(os.Getenv("CTF_CONNECT_BOXES_TO_USERNET_ONLY")))=="true")
	fmt.Println("Connect boxes to usernet only: ", connectBoxesOnlytoUserNet)


	// check docker requirement
	/*
		_, err := exec.LookPath("docker")
		if err != nil {
			log.Fatalf("Error Docker not found : %s", err)
		}
	*/

	// Instantiate a BBolt Database with a bucket dedicated for the configuration

	db, err := bolt.Open("./state.db", 0600, nil)
	if err != nil {
		log.Fatalf("Error creating Bbolt DB : %s", err)
	}
	db.Update(func(tx *bolt.Tx) error {
		_, err := tx.CreateBucketIfNotExists([]byte("State"))
		if err != nil {
			return fmt.Errorf("create bucket: %s", err)
		}
		return nil
	})
	db.Close()

	// Docker client
	dockerClient, err = client.NewClientWithOpts(client.WithVersion("1.38"))
	if err != nil {
		panic(err)
	}

}

func checkSecret(r *http.Request)(ret bool) {
	// If env not set, return ok
	if len(secret)<=0 {
		return true
	}

	// Get param
	urisecrets, ok := r.URL.Query()["secret"]
	if !ok || len(urisecrets[0]) < 1 {
		return false
	}
	urisecret := urisecrets[0]
	fmt.Println(secret)
	fmt.Println(urisecret)

	// Split param 
	params := strings.Split(urisecret, ".")
	if len(params) != 2 {
		return false
	}
	alea := params[0]
	hash := params[1]
	fmt.Println(alea)
	fmt.Println(hash)

	// Calc hash
	s := alea + secret
	fmt.Println(s)
	h := sha256.New()
	h.Write([]byte(s))
	bs := h.Sum(nil)
	fmt.Println(bs)
		
	hexbs := fmt.Sprintf("%x", bs)
	fmt.Println(hexbs)

	fmt.Println("hash ["+hash+"]")
	fmt.Println("calc ["+hexbs+"]")
	ret = ( strings.Compare(hexbs, hash) == 0 )
	fmt.Println(ret)
	return ret
}


//
// Ufw proxy
//

func ufw_status(proxyport int) {
	if proxyport == 0 {
		return
	}
	req := fmt.Sprintf("http://localhost:%d/?cmd=status", proxyport)
	response, err := http.Get(req)
	if err != nil {
		fmt.Printf("%s", err)
	} else {
		defer response.Body.Close()
		contents, err := ioutil.ReadAll(response.Body)
		if err != nil {
			fmt.Printf("%s", err)
		}
		fmt.Printf("%s\n", string(contents))
	}
}

func ufw_open_port(proxyport int, port string, ip string) {
	if proxyport == 0 {
		return
	}
	req := fmt.Sprintf("http://localhost:%d/?cmd=open&ip=%s&port=%s", proxyport, ip, port)
	response, err := http.Get(req)
	if err != nil {
		fmt.Printf("%s", err)
	} else {
		defer response.Body.Close()
		contents, err := ioutil.ReadAll(response.Body)
		if err != nil {
			fmt.Printf("%s", err)
		}
		fmt.Printf("%s\n", string(contents))
	}
}

func ufw_close_port(proxyport int, port string, ip string) {
	if proxyport == 0 {
		return
	}
	req := fmt.Sprintf("http://localhost:%d/?cmd=close&ip=%s&port=%s", proxyport, ip, port)
	response, err := http.Get(req)
	if err != nil {
		fmt.Printf("%s", err)
	} else {
		defer response.Body.Close()
		contents, err := ioutil.ReadAll(response.Body)
		if err != nil {
			fmt.Printf("%s", err)
		}
		fmt.Printf("%s\n", string(contents))
	}
}

//
//
// Docker API utils
//

func listImages(cli *client.Client) {

	//List all images available locally
	images, err := cli.ImageList(context.Background(), image.ListOptions{})
	if err != nil {
		panic(err)
	}

	fmt.Println("LIST IMAGES\n-----------------------")
	fmt.Println("Image ID | Repo Tags | Size")
	for _, image := range images {
		fmt.Printf("%s | %s | %d\n", image.ID, image.RepoTags, image.Size)
	}

}

func listSwarmNodes(cli *client.Client) {
	swarmNodes, err := cli.NodeList(context.Background(), types.NodeListOptions{})
	if err != nil {
		panic(err)
	}

	//List all nodes - works only in Swarm Mode
	fmt.Print("\n\n\n")
	fmt.Println("LIST SWARM NODES\n-----------------------")
	fmt.Println("Name | Role | Leader | Status")
	for _, swarmNode := range swarmNodes {
		fmt.Printf("%s | %s | isLeader = %t | %s\n", swarmNode.Description.Hostname, swarmNode.Spec.Role, swarmNode.ManagerStatus.Leader, swarmNode.Status.State)
	}

}

func listContainers(cli *client.Client) {
	//Retrieve a list of containers
	containers, err := cli.ContainerList(context.Background(), container.ListOptions{})
	if err != nil {
		panic(err)
	}

	fmt.Print("\n\n\n")
	fmt.Println("LIST CONTAINERS\n-----------------------")
	fmt.Println("Container Names | Image | Mounts")
	//Iterate through all containers and display each container's properties
	for _, container := range containers {
		fmt.Printf("%s | %s | %s\n", container.Names, container.Image, container.Mounts)
	}

}

//
func getNetworkId(netId string) (networkID string) {

	networkID = ""
	networks, err := dockerClient.NetworkList(ctx, network.ListOptions{})
	if err != nil {
		log.Printf("ERROR: getNetworkId() %s", err.Error())
	}
	for _, network := range networks {
		//fmt.Printf("[%s]-[%s]\n", network.Name, network.ID)
		if network.Name == netId {
			networkID = network.ID
		}
	}
	return
}

func getNetworkIdFromUID(uid string) (networkID string) {
	netName := "Net_" + uid
	networkID = getNetworkId(netName)
	return
}

//
//  image: prestashop/prestashop:latest
//  return prestashop
func imgBaseName(box string) (imgbasename string) {
	imgbasename=box 
	basepos := strings.Index(imgbasename, "/")
	if (strings.Contains(imgbasename, "/")) {
		imgbasename=imgbasename[basepos+1:len(box)]
	}
	baseversion := strings.Index(imgbasename, ":")
	if (strings.Contains(imgbasename, ":")) {
		imgbasename=imgbasename[:len(imgbasename)-baseversion-1]
	}
	return
}

//
// Create New Challenge Container
//
func createNewChallengeBox(requestId int, box string, duration string, port string, traefik_port string, uid string, publicurl string) (containerID string, err error) {
	ctx := context.Background()

	// Labels
	// PathPrefix:/dvwa/;ReplacePathRegex: ^/dvwa/(.*) /$1
	

	labels := map[string]string{
		"ctf-uid":        fmt.Sprintf("CTF_UID_%s", uid),
		"ctf-start-time": time.Now().Format("2006-01-02 15:04:05"),
		"ctf-duration":   duration,
		"traefik.enable": "false",
		"publicurl": publicurl,
		//"traefik.frontend.rule": fmt.Sprintf("PathPrefix:/%s_%s/", box, uid), //traefik.frontend.rule=Path:/yoloboard
		//"traefik.port":          fmt.Sprintf("%s", traefik_port),
	}
	env := []string{}

	if traefik_port != "" {
		log.Printf("[%d][%s] createNewChallengeBox %s : add labels for traefik_challsLAN with frontendrules", requestId, string(uid), box)
		if (connectBoxesOnlytoUserNet) {
			labels["traefik.docker.network"] = "Net_"+string(uid)
		} else {
			labels["traefik.docker.network"] = "traefik_challsLAN"
		}
		labels["traefik.frontend.rule"] = fmt.Sprintf("PathPrefix:/%s_%s/;ReplacePathRegex: ^/%s_%s/(.*) /$1", imgBaseName(box), uid, imgBaseName(box), uid)
		labels["traefik.backend"] = fmt.Sprintf("%s_%s", imgBaseName(box), uid)
		labels["com.docker.compose.service"] = fmt.Sprintf("%s_%s", imgBaseName(box), uid)		
		labels["traefik.enable"] = "true"
		labels["traefik.port"] = fmt.Sprintf("%s", traefik_port)
	}
	if box == "ctf-tool-xterm" {
		log.Printf("[%d][%s] createNewChallengeBox ctf-tool-xterm : set URLPREFIX override frontend rule", requestId, string(uid))
		env = append(env, fmt.Sprintf("URLPREFIX=/%s_%s", box, uid))
		labels["traefik.frontend.rule"] = fmt.Sprintf("PathPrefix:/%s_%s/", box, uid)
		// Remove all url path for ttyd
		labels["traefik.frontend.rule"] = fmt.Sprintf("PathPrefix:/%s_%s/;ReplacePathRegex: ^/%s_%s/(.*) /", box, uid, box, uid)
	}
	if box == "ctf-proxy" {
		log.Printf("[%d][%s] createNewChallengeBox ctf-proxy : Traefik route on CTFUID cookie", requestId, string(uid))
		labels["traefik.frontend.rule"] = fmt.Sprintf("PathPrefix:/proxy/;ReplacePathRegex: ^/proxy/(.*) /$1;HeadersRegexp: Cookie, CTFUID=%s", uid)

	}
	env = append(env, fmt.Sprintf("CTFUID=%s", uid))

	// Disable security for ctf-buffer
	// --security-opt seccomp=unconfined
	// docker run -it  --security-opt seccomp=unconfined ctf-buffer:latest /bin/bash
	secopt := []string{}
	if box == "ctf-buffer" {
		secopt = []string{"seccomp=unconfined"}
	} 
	/*
	// Warning : break supervisord based boxes !
	if  {
		secopt = []string{"no-new-privileges=true"}
	}
	*/
	// Port binding
	/*
		hostBinding := nat.PortBinding{
			HostIP:   "0.0.0.0",
			HostPort: "8999",
		}
		containerPort, err := nat.NewPort("tcp", string(port))
		if err != nil {
			panic("Unable to get the port")
		}
		portBinding := nat.PortMap{containerPort: []nat.PortBinding{hostBinding}}
	*/
	// You can define memory limit using Resources field of HostConfig struct.
	// Resources: container.Resources{ Memory:3e+7 }
	// https://godoc.org/github.com/docker/docker/api/types/container#Resources

	// Existe and is stopped ??
	challID := getAllChallengeBox(box, uid)

	// Create
	//storageOpt := map[string]string{"size": "2G"}
	if challID == "" {
		//
		// Allocate max resources
		//
		var  ContainerMemoryMax int64 = 1200e+6 // in bytes, 1 200 000 000, 1200Mb
		var  ContainerCpuMax int64 = 1e+8   // 1 CPU max per container
		if box == "ctf-kali-vnc" {
			ContainerMemoryMax = 1500e+6 // in bytes, 500Mb
			ContainerCpuMax = 1e+9   // 1 CPU max per ka licontainer
		}
		if box == "ctf-tool-xterm" {
			ContainerMemoryMax = 1500e+6 // in bytes, 500Mb
			ContainerCpuMax = 1e+9   // 1 CPU max per ka licontainer
		}
		//
		// Pull Images if needed
		//
		images, err := dockerClient.ImageList(ctx, image.ListOptions{})
		if err != nil {
			log.Printf("ImageList Error: %v", err)
		}
		imageOnDisk:=false
		imgversion:=box 
		if (!strings.Contains(box, ":")) {
			imgversion=box+":latest"
		}
		for _, image := range images {
			for _, tag := range image.RepoTags {				
				if (tag == imgversion) { imageOnDisk=true }
				//log.Printf("Image tags : %s %s %t", imgversion, tag, imageOnDisk)
			}
		}

		// Images must be pulled ?
		if (!imageOnDisk) {
			log.Printf("Image [%s] not found.", box)
			if (dockerimagepullpolicy == "PULLIFNOTONDISK") {
				log.Printf("Pulling image [%s]", box)
				events, err := dockerClient.ImagePull(ctx, box, image.PullOptions{})
				if err != nil {
					log.Printf("ImagePull Error: [%s] %v", box, err)	
				}

				// Download 
				d := json.NewDecoder(events)

				type Event struct {
					Status         string `json:"status"`
					Error          string `json:"error"`
					Progress       string `json:"progress"`
					ProgressDetail struct {
						Current int `json:"current"`
						Total   int `json:"total"`
					} `json:"progressDetail"`
				}

				var event *Event
				for {
					if err := d.Decode(&event); err != nil {
						if err == io.EOF {
							break
						}
						panic(err)
					}
					log.Printf("EVENT: %+v\n", event)
				}

				// Latest event for new image
				// EVENT: {Status:Status: Downloaded newer image for busybox:latest Error: Progress:[==================================================>]  699.2kB/699.2kB ProgressDetail:{Current:699243 Total:699243}}
				// Latest event for up-to-date image
				// EVENT: {Status:Status: Image is up to date for busybox:latest Error: Progress: ProgressDetail:{Current:0 Total:0}}
				if event != nil {
					if strings.Contains(event.Status, fmt.Sprintf("Downloaded newer image for %s", box)) {
						// new
						log.Println("new")
					}

					if strings.Contains(event.Status, fmt.Sprintf("Image is up to date for %s", box)) {
						// up-to-date
						log.Println("up-to-date")
					}
				} 
			} else {
				log.Printf("Setting: CTF_DOCKER_IMAGE_PULL_POLICY not allowing pull [%s]", dockerimagepullpolicy)
			}
		}

		//
		// Create docker 
		//
		imgbasename:=imgBaseName(box)
		log.Println("Creating %s", imgbasename)
		resp, err := dockerClient.ContainerCreate(ctx,
			&container.Config{
				Image:    box,  
				Labels:   labels,
				Hostname: imgbasename, //box
				Env:      env,
			},
			&container.HostConfig{
				AutoRemove:      true, //    (box != "ctf-tool-xterm"),
				PublishAllPorts: false,
				//--storage-opt size=120G
				//StorageOpt: storageOpt,
				// Error response from daemon: --storage-opt is supported only for overlay over xfs with 'pquota' mount option
				Resources: container.Resources{
					Memory:   ContainerMemoryMax,
					NanoCPUs: ContainerCpuMax,
				},
				//PortBindings: portBinding,

				//"SecurityOpt": [],
				//SecurityOpt: []string{ "apparmor:unconfined", "seccomp=unconfined"},
				// ?: no-new-privileges:true
				// ?: secopt = []string{"no-new-privileges"}
				// --security-opt=no-new-privileges 
				SecurityOpt: secopt,

				//
				// No logs in file
				/*
					LogConfig: container.LogConfig{
						Type:   "none",
						Config: map[string]string{},
					},
				*/
				//Type: string,  Config map[string]string
			},
			nil,
			/*
				&container.NetworkingConfig{
					EndpointsConfig ep,
				},*/
			nil, /* yolo */
			/**v1.Platform*/
			fmt.Sprintf("%s_%s", imgbasename, uid))
		if err != nil {
			//panic(err)
			log.Println("Error Creating %s", imgbasename)
			fmt.Sprintf("Ko. Cant create docker: %s", err)
			return "xx", err
		}
		challID = resp.ID
		log.Println("Ok Creating %s", imgbasename)
		// If xterm, add traefik_challsLAN
		//if box == "ctf-tool-xterm" {


		// Connect Boxe to Traefik_challsLAN
		if (! connectBoxesOnlytoUserNet) {
			if traefik_port != "" {
				log.Printf("[%d][%s] createNewChallengeBox Connecting to network: traefik_challsLAN", requestId, string(uid))
				nidweb := getNetworkId("traefik_challsLAN")
				if err := dockerClient.NetworkConnect(ctx, nidweb, challID, nil); err != nil {
					panic(err)
					fmt.Sprintf("Ko. Cant connect to network: %v", err)
					return "xx", err
				}
			}

			// If xterm, add traefikacme_default : connect to router
			/* YOLO
			if (box == "ctf-tool-xterm") || (box == "ctf-sshxterm") || (box == "ctf-mitmweb") {
				log.Printf("[%d][%s] createNewChallengeBox Connecting to network: traefikacme_default", requestId, string(uid))
				nidweb := getNetworkId("traefikacme_default")
				if err := dockerClient.NetworkConnect(ctx, nidweb, challID, nil); err != nil {
					//panic(err)
				}
			}
			*/
		}

		// If ctf-python, add traefik_challsLAN
		/*
			if (box == "ctf-python") || (box == "ctf-dvwa") || (box == "ctf-demo") {
				nidweb := getNetworkId("traefik_challsLAN")
				if err := dockerClient.NetworkConnect(ctx, nidweb, challID, nil); err != nil {
					panic(err)
				}
			}
		*/

		// Add user network
		nid := getNetworkIdFromUID(uid)
		if nid == "" {
			log.Printf("[%d][%s] createNewChallengeBox No User network found. Creating...", requestId, string(uid))
			start := time.Now().Unix()
			nid, _ = createNewUserNet(uid, 3600)
			duration := time.Now().Unix() - start
			log.Printf("[%d][%s] createNewChallengeBox User network creation took %d s", requestId, string(uid), duration)

		}


		// Connect User network to Traefik
		if (connectBoxesOnlytoUserNet) {
			connectUserNetToTraefik(nid)
			/*
			traefikid := getContainerIdByName("traefik")
			if err := dockerClient.NetworkConnect(ctx, nid, traefikid, nil); err != nil {
				// Network already connected ? Just pass 
				//panic(err)
			}
			*/
		}

		// Connect Box to User network
		if err := dockerClient.NetworkConnect(ctx, nid, challID, nil); err != nil {
			panic(err)
		} else {
			log.Printf("Connected box [%d] to User network [%s]", challID, nid)
		}

		// Remove default network : bridge
		nid = getNetworkId("bridge")
		if err := dockerClient.NetworkDisconnect(ctx, nid, challID, true); err != nil {
			panic(err)
		}
	} else {
		// Update box duration: Pb cant find api to set label... Oo
		/*
			labels["ctf-start-time"] = time.Now().Format("2006-01-02 15:04:05")
			container.UpdateConfig updateConfig
			dockerClient.ContainerUpdate(ctx, challID, updateConfig)
		*/
	}

	// Start container
	start2 := time.Now().Unix()
	log.Printf("[%d][%s] createNewChallengeBox Calling ContainerStart", requestId, string(uid))
	err = dockerClient.ContainerStart(ctx, challID, container.StartOptions{})
	duration2 := time.Now().Unix() - start2
	log.Printf("[%d][%s] createNewChallengeBox ContainerStart took %d s", requestId, string(uid), duration2)
	if err != nil {
		panic(err)
	}

	//fmt.Println(resp.ID)
	containerID = challID

	// Open firewall
	if ufwProxyPort > 0 {

		sshPort, err2 := getHostPublicPort(string(containerID))
		if err2 != nil {
			log.Printf(err2.Error())
			return
		}
		log.Printf("Open ufw port %s", sshPort)
		ufw_open_port(ufwProxyPort, sshPort, "12.0.0.10")
	}
	return
}


// Connect User network to Traefik
func connectUserNetToTraefik(nid string) (err error) {	
		ctx := context.Background()
		traefikid := getContainerIdByName("traefik")
		err = dockerClient.NetworkConnect(ctx, nid, traefikid, nil);
		//TODO
		// Error response from daemon: endpoint with name traefik already exists in network Net_mmeayndaujpxsdeg
		if err != nil {
			//panic(err)
			//fmt.Printf("Err: ", err)
		} else {
			fmt.Printf("Connected Traefik to User Net[%s]\n", nid)
		}
		return
}


// Connect All User networks to Traefik
func connectAllUserNetToTraefik() (err error) {	
	ctx := context.Background()
	traefikid := getContainerIdByName("traefik")
	networks, err := dockerClient.NetworkList(ctx, network.ListOptions{})
	if err != nil {
		// Pb cant get Network list
		log.Printf("ERROR: connectAllUserNetToTraefik() %s", err.Error())
	}
	for _, network := range networks {
		//fmt.Printf("[%s]-[%s]\n", network.Name, network.ID)
		if strings.HasPrefix(network.Name, "Net_") {
			//fmt.Printf("Connecting traefik to [%s]-[%s]\n", network.Name, network.ID)
			err := dockerClient.NetworkConnect(ctx, network.ID, traefikid, nil);
			// Error response from daemon: endpoint with name traefik already exists in network Net_mmeayndaujpxsdeg
			// Its ok
			if err != nil {
				//panic(err)
				//fmt.Printf("Err: ", err)
			} else {
				fmt.Printf("Connected Traefik to [%s]-[%s]\n", network.Name, network.ID)
			}
		}
	}
	return
}



/*
if (connectBoxesOnlytoUserNet) {
	connectUserNetToTraefik(nid)
}
*/

func createNewUserNet(uid string, duration int) (containerID string, err2 error) {
	labels := map[string]string{
		"ctf-uid":        fmt.Sprintf("CTF_UID_%s", uid),
		"ctf-start-time": time.Now().String(),
		"ctf-duration":   string(strconv.Itoa(duration))}

	ipamConfig := network.IPAMConfig{
		Subnet:  fmt.Sprintf("%d.%d.0.0/16", net_1, net_2),
		Gateway: fmt.Sprintf("%d.%d.0.1", net_1, net_2),
	}
	for try_create := true; try_create; {
		net_2++
		if net_2 > 250 {
			net_1++
			net_2 = 10
		}
		if net_1 > 250 {
			containerID = ""
			err2 = errors.New("No more IP network")
			return
		}
		ipamConfig = network.IPAMConfig{
			Subnet:  fmt.Sprintf("%d.%d.0.0/16", net_1, net_2),
			Gateway: fmt.Sprintf("%d.%d.0.1", net_1, net_2),
		}
		log.Printf("Try create subnet : %s", ipamConfig.Subnet)
		ipam := network.IPAM{
			//Driver: "Default",
			Config: []network.IPAMConfig{ipamConfig},
		}
		resp, err := dockerClient.NetworkCreate(
			ctx, fmt.Sprintf("Net_%s", uid),
			network.CreateOptions{
				Labels:   labels,
				IPAM:     &ipam,
				Internal: true}) // No external access
		if err != nil {
			log.Printf("Cant create subnet : %s", err)
			log.Printf("Try another network")
			//panic(err)
		} else {
			containerID = resp.ID
			try_create = false
		}
	}

	log.Printf("Created subnet: %s", ipamConfig.Subnet)
	log.Printf("Subnet ID : %s", containerID)
	//fmt.Println(containerID)
	/*
		containerIDDirty, err := exec.Command(
			"docker", "network", "create",
			"--label", fmt.Sprintf("ctf-uid=CTF_UID_%s", uid),
			fmt.Sprintf("Net_%s", uid),
		).Output()
		containerID = bytes.TrimSpace(containerIDDirty)
	*/
	return
}

func oldcreateNewChallengeBox(box string, duration, port string) (containerID []byte, err error) {
	/*
		containerIDDirty, err := exec.Command(
			"docker", "container", "run",
			"--detach", "--rm",
			"--publish", fmt.Sprintf("%d", port),
			fmt.Sprintf("%s", box),
			"sleep", fmt.Sprintf("%d", duration)).Output()
		containerID = bytes.TrimSpace(containerIDDirty)
	*/
	return
}

func getContainerUserNetIP(containerID string, uid string) (ip string, err error) {

	ip = ""
	containers, err := dockerClient.ContainerList(context.Background(), container.ListOptions{})
	if err != nil {
		panic(err)
	}

	for _, container := range containers {
		if container.ID == containerID {
			if container.NetworkSettings != nil {
				fmt.Println(container.NetworkSettings.Networks)
				if container.NetworkSettings.Networks["Net_"+uid] != nil {
					fmt.Println(container.NetworkSettings.Networks["Net_"+uid])
					ip = container.NetworkSettings.Networks["Net_"+uid].IPAddress
					return
				}
			}
		}

	}
	return
}

func getHostPublicPort(containerID string) (port string, err error) {

	port = "0"
	containers, err := dockerClient.ContainerList(context.Background(), container.ListOptions{})
	if err != nil {
		panic(err)
	}

	//fmt.Println("===")
	for _, container := range containers {
		if container.ID == containerID {
			if len(container.Ports) >= 1 {
				//fmt.Println(container.Ports[0].PublicPort)
				port = fmt.Sprintf("%d", container.Ports[0].PublicPort)
			}
			/*
				if container.NetworkSettings != nil {
					fmt.Println(container.NetworkSettings.Networks)
				}*/
		}

	}
	/*
		fmt.Println("===")
		port, err = exec.Command(
			"docker", "inspect",
			"-f", "{{range $p, $conf := .NetworkSettings.Ports}} {{(index $conf 0).HostPort}} {{end}}",
			fmt.Sprintf("%s", containerID)).Output()
		if err != nil {
			port = bytes.TrimSpace(port)
		}*/
	return
}

func terminateContainer(containerID string) error {
	fmt.Printf("Terminate [%s]\n", containerID)

	// Open firewall
	if ufwProxyPort > 0 {

		sshPort, err2 := getHostPublicPort(string(containerID))
		if err2 != nil {
			log.Printf(err2.Error())
			return (err2)
		}
		log.Printf("Close ufw rule for associated port %s", sshPort)
		ufw_close_port(ufwProxyPort, sshPort, "12.0.0.10")
	}

	
	err := dockerClient.ContainerStop(ctx, containerID, container.StopOptions{})
	if err != nil {
		panic(err)
	}
	return err
}

func getChallengeBox(box string, uid string) (containerID string) {
	containerID = ""
	containers, err := dockerClient.ContainerList(ctx, container.ListOptions{})
	if err != nil {
		return
	}

	findName := fmt.Sprintf("/%s_%s", box, uid)
	for _, cont := range containers {
		_, prs := cont.Labels["ctf-uid"]
		if prs {
			//fmt.Printf("[%s][%s]", cont.Names[0], findName)
			//fmt.Println()
			if cont.Names[0] == findName {
				containerID = cont.ID
				return
			}
		}
	}
	return
}

func getContainerIdByName(name string) (containerID string) {
	containerID = ""
	filter := filters.NewArgs(filters.Arg("name", fmt.Sprintf("^%s$", name)))
	containers, err := dockerClient.ContainerList(ctx, container.ListOptions{Filters: filter})
	if err != nil {
		return
	}

	if len(containers) > 0 {
		containerID = containers[0].ID
	}
	return
}

func getAllChallengeBox(box string, uid string) (containerID string) {
	containerID = ""
	containers, err := dockerClient.ContainerList(ctx, container.ListOptions{All: true})
	if err != nil {
		return
	}

	findName := fmt.Sprintf("/%s_%s", box, uid)
	for _, cont := range containers {
		_, prs := cont.Labels["ctf-uid"]
		if prs {
			//fmt.Printf("[%s][%s]", cont.Names[0], findName)
			//fmt.Println()
			if cont.Names[0] == findName {
				containerID = cont.ID
				return
			}
		}
	}
	return
}


func getImageTraefikPort(imageName string) (port string) {
	port = ""

	for _, chall := range challenges {
		if chall.Image == imageName {
			port = chall.TraefikPort

			return
		}
	}

	
	return
}


func listChallengeBox(w http.ResponseWriter, r *http.Request) {

	requestId = requestId + 1
	
	// check secret 
	ok:= checkSecret(r)
	if !ok  {
		log.Printf("[%d][xx] stopChallengeBox 'secret' false or missing", requestId)
		fmt.Fprintf(w, "ko, invalid request")
		return
	}

	uids, ok := r.URL.Query()["uid"]
	filter_uid :=""
	if !ok || len(uids[0]) < 1 {
		filter_uid =""
	} else {
		filter_uid = "CTF_UID_"+uids[0]
	}

	json := "[\n"
	containers, err := dockerClient.ContainerList(ctx, container.ListOptions{})
	if err != nil {
		json += "]"
		fmt.Fprintf(w, json)
		fmt.Println(json)
		return
	}

	count := len(containers)
	log.Printf("-- listChallengeBox : %d containers", count)
	for _, cont := range containers {
		uid, prs := cont.Labels["ctf-uid"]
		if prs {
			if ((filter_uid=="") || (filter_uid!="" && filter_uid==uid)) {
				raw_uid := strings.Replace(uid, "CTF_UID_","", 1)
				if len(json) > 3 {
					json += ",\n"
				}
				contname := cont.Names[0]
				if (contname[0]=='/') {
					contname = contname[1:]
				}
				json += "{"
				json += "\"Image\":\"" + cont.Image + "\", "
				json += "\"Name\":\"" + contname + "\", "
				//json += "\"Id\":\"" + cont.ID + "\", "
				//json += "\"Uid\":\"" + uid + "\", "
				json += "\"Start\":\"" + cont.Labels["ctf-start-time"] + "\", "
				json += "\"Duration\":\"" + cont.Labels["ctf-duration"] + "\", "
				fmt.Printf("Name: %s\n",contname)
				fmt.Printf("Image: %s\n",cont.Image)
				fmt.Printf("UID: %s\n", uid)

				//fmt.Println(cont.Labels)
				sshPort, err := getHostPublicPort(cont.ID)
				if err != nil {
					fmt.Printf("no port\n")
					json += "\"hostport\":\"0\""
				} else {
					port := strings.TrimSpace(string(sshPort))
					p, _ := strconv.Atoi(port)
					fmt.Printf("port (%d)\n", p)
					json += "\"hostport\":\"" + sshPort + "\""
				}

				userNetIp, err := getContainerUserNetIP(cont.ID, raw_uid)
				if err != nil {
					fmt.Printf("no user net ip\n")
					json += ", \"ip\":\"\""
				} else {
					fmt.Printf("ip: %s\n", userNetIp)
					json += ", \"ip\":\"" + userNetIp + "\""
				}
				
				
				httpPort := getImageTraefikPort(cont.Image)				
				fmt.Printf("httpport: %s\n", httpPort)
				json += ", \"httpport\":\"" + httpPort + "\""
				
				
			

				json += "}"
			}
		}
	}
	json += "]"
	fmt.Fprintf(w, json)
	fmt.Println(json)
}


const uid_allowed_chars = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ1234567890_-."
func IsUIDFormatValid(s string) bool {
   for _, char := range s {  
      if !strings.Contains(uid_allowed_chars, strings.ToLower(string(char))) {
         return false
      }
   }
   return true
}


func createChallengeBox(w http.ResponseWriter, r *http.Request) {

	requestId = requestId + 1

	// check secret 
	ok:= checkSecret(r)
	if !ok  {
		log.Printf("[%d][xx] createChallengeBox 'secret' false or missing", requestId)
		fmt.Fprintf(w, "ko, invalid request")
		return
	}

	// Get uid
	uids, ok := r.URL.Query()["uid"]
	if !ok || len(uids[0]) < 1 {
		log.Printf("[%d][xx] createChallengeBox 'uid' is missing", requestId)
		fmt.Fprintf(w, "ko, invalid request")
		return
	}
	uid := uids[0]
	log.Printf("[%d][%s] createChallengeBox uid=%s", requestId, string(uid), string(uid))

	// Is uid allowed ?
	if len(uid)>32 {
		log.Printf("[%d][%s] createChallengeBox 'uid' too long", requestId, string(uid))
		fmt.Fprintf(w, "ko, invalid request")
		return
	}
	if (! IsUIDFormatValid(uid)) {
		log.Printf("[%d][%s] createChallengeBox 'uid' bad chars", requestId, string(uid))
		fmt.Fprintf(w, "ko, invalid request")
		return
	}

	// get Cid
	cids, ok := r.URL.Query()["cid"]
	if !ok || len(cids[0]) < 1 {
		log.Printf("[%d][%s] createChallengeBox 'cid' is missing", requestId, string(uid))
		fmt.Fprintf(w, "ko, invalid request")
		return
	}
	cid := cids[0]
	log.Printf("[%d][%s] createChallengeBox cid=%s", requestId, string(uid), string(cid))

	// find entry
	var cindex int = -1
	for index, chall := range challenges {
		//log.Println("Search: " + string(chall.id))
		if chall.Id == cid {
			cindex = index
		}
	}

	// Get public url
	publicurl := ""
	publicurls, ok := r.URL.Query()["publicurl"]
	if ok  {
		publicurl = publicurls[0]
	} 
	
	image:=""
	lifetime:="1800"
	port:="80"
	traefikport:="80"
	if cindex == -1 {
		log.Printf("[%d][%s] createChallengeBox cid=%s not found", requestId, string(uid), string(cid))
		imgs, ok := r.URL.Query()["img"]
		if !ok || len(imgs[0]) < 1 {
			log.Println("No img in url")
			fmt.Fprintf(w, "ko, invalid request")
			return
		}
		image = imgs[0]
	} else {
		image=challenges[cindex].Image
		lifetime=challenges[cindex].Duration
		port=challenges[cindex].Port
		traefikport=challenges[cindex].TraefikPort
	}

	// Container already exist ?
	boxID := getChallengeBox(
		imgBaseName(image),
		uid,
	)
	if boxID != "" {
		log.Printf("[%d][%s] createChallengeBox Container already exists", requestId, string(uid))
		sshPort, _ := getHostPublicPort(string(boxID))
		userNetIp, _ := getContainerUserNetIP(boxID, string(uid))
		httpPort := getImageTraefikPort(imgBaseName(image))	
		fmt.Fprintf(w, "{\"Name\":\"%s\", \"Port\":\"%s\", \"Ip\":\"%s\", \"HttpPort\":\"%s\"}",  
			imgBaseName(image)+"_"+uid, sshPort, userNetIp, httpPort)
		
		return
	}

	// create docker
	log.Printf("[%d][%s] createChallengeBox Starting new container [%s, %s, %s]", requestId, string(uid),
		string(cid), image, port )

	start := time.Now().Unix()
	boxID, err := createNewChallengeBox(
		requestId,
		image,
		lifetime,
		port,
		traefikport,
		uid,
		publicurl,
	)
	duration := time.Now().Unix() - start
	if err != nil {
		log.Printf("[%d][%s] createChallengeBox Error creating container: "+err.Error(), requestId, string(uid))
		fmt.Fprintf(w, "ko")
		return
	} else {
		log.Printf("[%d][%s] createChallengeBox New container created in %d s, ID="+string(boxID), requestId, string(uid), duration)
	}

	sshPort, err := getHostPublicPort(string(boxID))
	if err != nil {
		fmt.Fprintf(w, "{\"Name\":\"%s\", \"Port\":\"%s\"}", imgBaseName(image)+"_"+uid, "0")
	} else {
		fmt.Fprintf(w, "{\"Name\":\"%s\", \"Port\":\"%s\"}",  imgBaseName(image)+"_"+uid, sshPort)
	}

}

func createUserNet(w http.ResponseWriter, r *http.Request) {

	// Get uid
	uids, ok := r.URL.Query()["uid"]
	if !ok || len(uids[0]) < 1 {
		log.Println("Url Param 'uid' is missing")
		return
	}
	uid := uids[0]
	log.Println("createUserNet: " + string(uid))

	// create docker
	boxID, err := createNewUserNet(uid, CONST_USER_NET_DURATION)

	if err != nil {
		log.Println("error: " + err.Error())
		fmt.Fprintf(w, "ko")
	} else {
		log.Println("boxID is: " + string(boxID))
		fmt.Fprintf(w, "ok")
	}

}

/*
func createUserTerm(w http.ResponseWriter, r *http.Request) {
	fmt.Fprintf(w, "Create box")

	// Get uid
	uids, ok := r.URL.Query()["uid"]
	if !ok || len(uids[0]) < 1 {
		log.Println("Url Param 'uid' is missing")
		return
	}
	uid := uids[0]
	log.Println("Url Param 'uid' is: " + string(uid))

	// Is uid allowed ?

	// get Cid
	cids, ok := r.URL.Query()["cid"]
	if !ok || len(cids[0]) < 1 {
		log.Println("Url Param 'cid' is missing")
		return
	}
	cid := cids[0]
	log.Println("Url Param 'cid' is: " + string(cid))

	// find entry
	var cindex int = -1
	for index, chall := range challenges {
		log.Println("Search: " + string(chall.id))
		if chall.id == cid {
			cindex = index
		}
	}

	// create docker
	if cindex > -1 {
		log.Println("Starting new docker box")
		log.Println("id   : " + string(challenges[cindex].id))
		log.Println("image: " + string(challenges[cindex].image))
		log.Println("port : " + string(challenges[cindex].port))
		boxID, err := createNewChallengeBox(
			challenges[cindex].image,
			challengeBoxDockerLifespan,
			challenges[cindex].port,
			uid,
		)

		if err != nil {
			log.Println("error: " + err.Error())
			http.Error(w, err.Error(), http.StatusInternalServerError)
		} else {
			log.Println("boxID is: " + string(boxID))
		}

	} else {
		log.Println("cid not found : " + string(cid))
	}
}
*/
func cleanDBSav() {

	containers, err := dockerClient.ContainerList(ctx, container.ListOptions{})
	//containerSet := set.NewSetFromSlice(containers)
	if err != nil {
		panic(err)
	}
	count := len(containers)
	log.Printf("-- Watch : %d containers", count)
	for _, cont := range containers {
		fmt.Printf("ID [%s]\n", cont.ID)
		fmt.Println(cont.Names)
		uid, prs := cont.Labels["ctf-uid"]
		if prs {
			fmt.Printf("Is from %s\n", uid)

			//fmt.Println(cont.Labels)
			sshPort, err := getHostPublicPort(cont.ID)
			if err != nil {
				fmt.Printf("no port\n")
			} else {
				port := strings.TrimSpace(string(sshPort))
				p, _ := strconv.Atoi(port)
				fmt.Printf("port (%d)\n", p)
			}
		}
	}

}

func oldcleanDB() {

	containers, err := dockerClient.ContainerList(ctx, container.ListOptions{})
	//containerSet := set.NewSetFromSlice(containers)
	if err != nil {
		panic(err)
	}
	db.View(func(tx *bolt.Tx) error {
		// Assume bucket exists and has keys
		//b := tx.Bucket([]byte("State"))
		// TODO check whether DB contains a containerid in the slice containers
		return nil
	})

	fmt.Printf("%v\n", containers)

}

func stopChallengeBox(w http.ResponseWriter, r *http.Request) {

	requestId = requestId + 1

	// check secret 
	ok:= checkSecret(r)
	if !ok  {
		log.Printf("[%d][xx] stopChallengeBox 'secret' false or missing", requestId)
		fmt.Fprintf(w, "ko, invalid request")
		return
	}

	// Get uid
	uids, ok := r.URL.Query()["uid"]
	if !ok || len(uids[0]) < 1 {
		log.Printf("[%d][xx] stopChallengeBox uid is missing", requestId)
		fmt.Fprintf(w, "ko, invalid request")
		return
	}
	uid := uids[0]
	log.Printf("[%d][%s] stopChallengeBox uid="+string(uid), requestId, string(uid))

	// Is uid allowed ?

	// get Cid
	cids, ok := r.URL.Query()["cid"]
	if !ok || len(cids[0]) < 1 {
		log.Printf("[%d][%s] stopChallengeBox cid is missing", requestId, string(uid))
		fmt.Fprintf(w, "ko, invalid request")
		return
	}
	cid := cids[0]
	log.Printf("[%d][%s] stopChallengeBox cid="+string(cid), requestId, string(uid))

	// find entry
	var cindex int = -1
	for index, chall := range challenges {
		//log.Println("Search: " + string(chall.Id))
		if chall.Id == cid {
			cindex = index
		}
	}
	image:=""
	if cindex == -1 {
		log.Printf("[%d][%s] stopChallengeBox cid=%s not found", requestId, string(uid), string(cid))
		imgs, ok := r.URL.Query()["img"]
		if !ok || len(imgs[0]) < 1 {
			log.Println("No img in url")
			fmt.Fprintf(w, "ko, invalid request")
			return
		}
		image = imgs[0]
	} else {
		image=challenges[cindex].Image
	}


	// Existe ?
	boxID := getChallengeBox(
		imgBaseName(image),
		uid,
	)

	// Stop
	if boxID != "" {
		log.Printf("[%d][%s] stopChallengeBox container found. Stopping "+boxID, requestId, string(uid))
		err := dockerClient.ContainerStop(ctx, boxID, container.StopOptions{})
		if err != nil {
			log.Printf("[%d][%s] stopChallengeBox Pb stopping "+boxID, requestId, string(uid))
			fmt.Fprintf(w, "Ko, Problem stopping")
		} else {
			log.Printf("[%d][%s] stopChallengeBox Stopped "+boxID, requestId, string(uid))
			fmt.Fprintf(w, "Stopped")
		}
		return
	}
	log.Printf("[%d][%s] stopChallengeBox container not found.", requestId, string(uid))
	fmt.Fprintf(w, "Cant find box")
}

func statusChallengeBox(w http.ResponseWriter, r *http.Request) {

	// Get uid
	uids, ok := r.URL.Query()["uid"]
	if !ok || len(uids[0]) < 1 {
		log.Println("statusChallengeBox 'uid' is missing")
		fmt.Fprintf(w, "ko")
		return
	}
	uid := uids[0]
	log.Println("statusChallengeBox 'uid' is: " + string(uid))

	// Is uid allowed ?

	// get Cid
	cids, ok := r.URL.Query()["cid"]
	if !ok || len(cids[0]) < 1 {
		log.Println("statusChallengeBox'cid' is missing")
		fmt.Fprintf(w, "ko")
		return
	}
	cid := cids[0]
	log.Println("statusChallengeBox 'cid' is: " + string(cid))

	// find image
	var image string =""
	var cindex int = -1
	for index, chall := range challenges {
		//log.Println("Search: " + string(chall.Id))
		if chall.Id == cid {
			cindex = index
			image = challenges[cindex].Image
		}
	}
	if cindex == -1 {
		log.Println("cid not found : " + string(cid))
		// Get image from url
		imgs, ok := r.URL.Query()["img"]
		if !ok || len(imgs[0]) < 1 {
			log.Println("No img in url")
			fmt.Fprintf(w, "ko")
			return
		}
		image = imgs[0]		
	}

	// Existe ?
	boxID := getChallengeBox(
		imgBaseName(image),
		uid,
	)

	if boxID != "" {
		log.Printf("[%d][%s] createChallengeBox Container already exists", requestId, string(uid))
		sshPort, _ := getHostPublicPort(string(boxID))
		userNetIp, _ := getContainerUserNetIP(boxID, string(uid))
		httpPort := getImageTraefikPort(imgBaseName(image))	
		fmt.Fprintf(w, "{\"Name\":\"%s\", \"Port\":\"%s\", \"Ip\":\"%s\", \"HttpPort\":\"%s\"}",  
			imgBaseName(image)+"_"+uid, sshPort, userNetIp, httpPort)
		
		return
	}
	/*
	if boxID != "" {
		sshPort, err := getHostPublicPort(string(boxID))
		if err != nil {
			log.Println("statusChallengeBox : Not running")
			fmt.Fprintf(w, "Ko")

		} else {
			log.Println("statusChallengeBox : Running")
			fmt.Fprintf(w, "{\"Name\":\"%s\", \"Port\":\"%s\"}", imgBaseName(image)+"_"+uid, sshPort)
		}
		return
	}*/
	fmt.Fprintf(w, "Ko")
}

func cleanDB() {

	containers, err := dockerClient.ContainerList(ctx, container.ListOptions{})
	//containerSet := set.NewSetFromSlice(containers)
	if err != nil {
		panic(err)
	}
	//count := len(containers)
	//log.Printf("-- Watch : %d containers", count)
	for _, cont := range containers {
		//fmt.Printf("ID [%s] [%s]\n", cont.ID, cont.Names[0])
		format := "2006-01-02 15:04:05"
		ctf_start_time, prs := cont.Labels["ctf-start-time"]
		ctf_duration, prs := cont.Labels["ctf-duration"]
		sec, _ := strconv.Atoi(ctf_duration)
		if prs {
			start_time, _ := time.Parse(format, ctf_start_time)
			//2019-05-17 12:10:58.312295116 +0000 UTC m=+60.300201465]
			end_time := start_time.Add(time.Second * time.Duration(sec))
			//fmt.Printf("Start [%s][%s] Duration [%s] End[%s] Now[%s]\n",
			//	ctf_start_time, start_time.Format(format),
			//	ctf_duration, end_time, time.Now().String())
			if end_time.Before(time.Now()) {
				//fmt.Println("Terminate")
				terminateContainer(cont.ID)
			}
			//fmt.Println(cont.Labels)

		}
	}
	//2019-05-18 09:23:21

	// Check All User net are connected to TraefikLan
	if (connectBoxesOnlytoUserNet) {
		connectAllUserNetToTraefik()
	}
}

func Keys(m map[string]interface{}) (keys []string) {
	for k := range m {
		keys = append(keys, k)
	}
	return keys
}

type Yolo struct {
	Id       string
	Image    string
	Port     string
	Duration string
}

func readConfigFile(filename string) {
	var chall Challenge
	/*
		var yolo Yolo
		bb := []byte(`{ "Id":"1", "Image":"ctf", "Port": "22"}`)
		err := json.Unmarshal(bb, &yolo)
		if err != nil {
			log.Printf("Error parsing %s", err.Error)
			return
		}
		fmt.Println(yolo)
	*/
	//b := []byte(`{ "Name":"Bob","Food":"Pickle"}`)
	//b := []byte(`{ "id":"1","image":"ctf-tool-xterm"}`)

	fmt.Printf("readConfigFile(%s)\n", filename)
	content, err := ioutil.ReadFile(filename)
	if err != nil {
		log.Printf("Error opening file %s", err.Error())
		return
	}
	//fmt.Println(content)
	lines := strings.Split(string(content), "\n")
	for _, ch := range lines {
		fmt.Println("Parsing [" + ch + "]")
		s := strings.Split(ch, "#")
		ch1 := s[0]
		if strings.Contains(ch1, "id") {
			err = json.Unmarshal([]byte(ch1), &chall)
			if err != nil {
				log.Printf("Error parsing %s", err.Error())
				return
			}
			fmt.Println(chall)
			challenges = append(challenges, chall)
		}
	}

	/*
		jsonFile, err := os.Open(fn)
		if err != nil {
			log.Printf("Can t read config file %s", err.Error)
			return;
		}
		defer jsonFile.Close()
		byteValue, err1 := ioutil.ReadAll(jsonFile)
		if err1 != nil {
			log.Printf("Error read all",  err1.Error)
			return;
		}


		var challs Challenges
		err = json.Unmarshal(byteValue, &challs)
		if err != nil {
			log.Printf("Error parsing %s", err.Error)
			return;
		}
		fmt.Println(challs)
	*/
	/*
		var result map[string]interface{}
		json.Unmarshal([]byte(byteValue), &result)
		fmt.Println(result)
		fmt.Println(result["challenges"])
		for _, ch := range Keys(result) {
			fmt.Println(ch)
			//challenges = append(challenges, ch)
		}

	*/
	fmt.Printf("readConfigFile(): ok")
}

func main() {
	requestId = 0
	net_1 = 16
	net_2 = 1

	fmt.Println("Challenge box provider Starting\n")
	flag.Parse()

	readConfigFile("/var/challenge-box-provider/challenge-box-provider.cfg")
	fmt.Println(challenges)

	go func() {
		for {
			// Wait for 10s.
			cleanDB()
			time.Sleep(10 * time.Second)
		}
	}()

	//http.Handle("/", http.FileServer(http.Dir("./src")))

	http.HandleFunc("/listChallengeBox/", listChallengeBox)
	http.HandleFunc("/createUserNet/", createUserNet)
	http.HandleFunc("/createChallengeBox/", createChallengeBox)
	http.HandleFunc("/statusChallengeBox/", statusChallengeBox)
	http.HandleFunc("/stopChallengeBox/", stopChallengeBox)

	log.Fatal(http.ListenAndServe(httpServerListener, nil))

}
