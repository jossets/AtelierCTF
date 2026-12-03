#
#
# docker run -it --rm -v "$PWD":/go/src/myapp -w /go/src/myapp golang:1.12 go build -v
#
# docker build -t challenge-box-provider .
FROM golang:1.23

COPY main.go /go/src/challenge-box-provider/main.go
#COPY go.mod /go/src/challenge-box-provider/go.mod
WORKDIR /go/src/challenge-box-provider
RUN go mod init
RUN cat /go/src/challenge-box-provider/go.mod;
#RUN echo "require github.com/docker/docker/api/types v25.0.0">/go/src/challenge-box-provider/go.mod
RUN cat /go/src/challenge-box-provider/go.mod
#RUN go env -w GO111MODULE=off
RUN go get -v . 
#old patch, non more needed RUN mv /go/src/github.com/docker/docker/vendor/github.com/docker/go-connections/{nat,nat.old}
RUN go build -v




FROM ubuntu:22.04
COPY --from=0  /go/src/challenge-box-provider/challenge-box-provider /sbin/challenge-box-provider 


CMD ["/sbin/challenge-box-provider"]
 
#module=$(go list -f '{{.Module.Path}}' .)
#go mod tidy
#go get -d -t $(go mod graph | grep "^$module" | cut -d ' ' -f 2 | sed 's/@.*/@upgrade/g')
#go mod tidy
#go mod download