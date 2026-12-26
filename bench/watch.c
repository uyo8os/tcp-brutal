// SPDX-License-Identifier: GPL-2.0
// Guest-only observer. One sender, one measured connection per module load.
// Never installed by DKMS. Only read RACK at local IPv4 output.
#include <linux/module.h>
#include <linux/netfilter_ipv4.h>
#include <net/tcp.h>

static unsigned int peak, samples, raised, last, rises;
module_param(peak, uint, 0444);
module_param(samples, uint, 0444);
module_param(raised, uint, 0444);
module_param(rises, uint, 0444);
static DEFINE_SPINLOCK(obs_lock);

static unsigned int observe(void *priv, struct sk_buff *skb, const struct nf_hook_state *state)
{
    const struct sock *sk = state->sk;
    unsigned int steps;

    if (!sk || sk != skb->sk || !sk_fullsock(sk) || sk->sk_protocol != IPPROTO_TCP ||
        sk->sk_family != AF_INET || sk->sk_state != TCP_ESTABLISHED ||
        sk->sk_num != 9021 || inet_sk(sk)->inet_saddr != htonl(0x0a590001))
        return NF_ACCEPT;
    steps = READ_ONCE(tcp_sk(sk)->rack.reo_wnd_steps);
    spin_lock_bh(&obs_lock);
    samples++;
    peak = max(peak, steps);
    raised += steps > 1;
    rises += steps > 1 && steps > last;
    last = steps;
    spin_unlock_bh(&obs_lock);
    return NF_ACCEPT;
}

static const struct nf_hook_ops hook = {
    .hook = observe,
    .pf = NFPROTO_IPV4,
    .hooknum = NF_INET_LOCAL_OUT,
    .priority = NF_IP_PRI_FIRST + 1,
};

static int watch_add(struct net *net)
{
    return nf_register_net_hook(net, &hook);
}

static void watch_del(struct net *net)
{
    nf_unregister_net_hook(net, &hook);
}

static struct pernet_operations nets = {.init = watch_add, .exit = watch_del};

static int __init start_watch(void)
{
    return register_pernet_subsys(&nets);
}

static void __exit stop_watch(void)
{
    unregister_pernet_subsys(&nets);
    synchronize_net();
}

module_init(start_watch);
module_exit(stop_watch);
MODULE_LICENSE("GPL");
