#define _GNU_SOURCE
#include <arpa/inet.h>
#include <linux/tcp.h>
#include <poll.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#define OK(x) do { if ((x)<0) {perror(#x);exit(1);} } while (0)
static double now(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC,&t);
    return t.tv_sec + t.tv_nsec / 1e9;
}
int main(int argc, char **argv) {
    int tx=argc>4, n=atoi(argv[1]), seconds=atoi(argv[2]), dual=atoi(argv[3]);
    struct pollfd p[64];
    char buf[65536]={0};
    int listener=socket(AF_INET,SOCK_STREAM,0), one=1;
    struct sockaddr_in a={.sin_family=AF_INET,.sin_port=htons(9011)};
    if(n<1||n>64) return 1;
    if(tx) {
        OK(setsockopt(listener,SOL_SOCKET,SO_REUSEADDR,&one,sizeof(one)));
        OK(bind(listener,(void*)&a,sizeof(a)));
        OK(listen(listener,n));
    }
    for(int i=0;i<n;i++){
        int f=tx?accept(listener,NULL,NULL):socket(AF_INET,SOCK_STREAM,0);
        OK(f);
        p[i]=(struct pollfd){f,tx?POLLOUT:POLLIN,0};
        if(tx){
            OK(setsockopt(f,IPPROTO_TCP,TCP_CONGESTION,argv[4],strlen(argv[4])));
            if(!strcmp(argv[4],"brutal")){
                struct __attribute__((packed)){uint64_t rate;uint32_t gain;uint64_t group;} b={125000ULL*atoi(argv[5]),20,42};
                OK(setsockopt(f,IPPROTO_TCP,23301,&b,sizeof(b)));
            }
        }else{
            a.sin_port=0;
            a.sin_addr.s_addr=inet_addr(dual && i%2?"10.89.0.3":"10.89.0.2");
            OK(bind(f,(void*)&a,sizeof(a)));
            a.sin_port=htons(9011);
            a.sin_addr.s_addr=inet_addr("10.89.0.1");
            OK(connect(f,(void*)&a,sizeof(a)));
        }
    }
    if(!tx) OK(send(p[0].fd,"s",1,0));
    else if(read(p[0].fd,buf,1)!=1) return 2;
    double start=now();
    unsigned long long bytes[2]={0},last=0;
    int tick=0;
    while(tick<seconds){
        OK(poll(p,n,10));
        for(int i=0;i<n;i++){
            if(!p[i].revents) continue;
            int k=tx?send(p[i].fd,buf,sizeof(buf),MSG_DONTWAIT|MSG_NOSIGNAL):recv(p[i].fd,buf,sizeof(buf),MSG_DONTWAIT);
            if(k<0){
                if(errno==EAGAIN)continue;
                if(tx && now()-start>seconds-0.2)break;
                OK(k);
            }
            if(!k) return 3;
            bytes[dual && i%2]+=k;
        }
        if(now()-start>=tick+1){
            tick++;
            if(tx){
                unsigned long long ret=0;
                unsigned rtt=0;
                for(int i=0;i<n;i++){
                    struct tcp_info t={0};socklen_t l=sizeof(t);
                    OK(getsockopt(p[i].fd,IPPROTO_TCP,TCP_INFO,&t,&l));
                    ret+=t.tcpi_total_retrans;
                    rtt+=t.tcpi_rtt;
                }
                printf("TX %d %llu %u\n",tick,ret-last,rtt/n);
                last=ret;
            }else printf("RX %d %.2f %.2f\n",tick,bytes[0]*8e-6,bytes[1]*8e-6);
            bytes[0]=bytes[1]=0;
        }
    }
    if(tx) usleep(300000);
    else for(int i=0;i<n;i++){
        struct linger rst={1,0};
        OK(setsockopt(p[i].fd,SOL_SOCKET,SO_LINGER,&rst,sizeof(rst)));
        close(p[i].fd);
    }
}
