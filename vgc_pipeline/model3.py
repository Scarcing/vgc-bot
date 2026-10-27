"""Larger recurrent scorer with an explicit legal hard-switch action class."""
import torch
from torch import nn


class Policy3(nn.Module):
    def __init__(self,config):
        super().__init__()
        h=config['hidden'];self.hidden=h
        self.observation=nn.Sequential(nn.Linear(config['observation_dim'],h),nn.Tanh())
        self.memory=nn.GRUCell(h,h)
        self.action=nn.Sequential(nn.Linear(config['action_dim'],h),nn.Tanh())
        self.score=nn.Sequential(nn.Linear(h*3,h),nn.Tanh(),nn.Linear(h,1))
        self.value=nn.Linear(h,1)
        self.switch_gate=nn.Linear(h,3)
        nn.init.zeros_(self.switch_gate.weight)
        with torch.no_grad():self.switch_gate.bias.copy_(torch.tensor([4.,0.,-4.]))

    def forward_batch(self,observation,actions,hidden,mask,classes):
        state=self.memory(self.observation(observation),hidden)
        action=self.action(actions)
        expanded=state[:,None,:].expand_as(action)
        raw=self.score(torch.cat([expanded,action,expanded*action],dim=-1)).squeeze(-1).float()
        gate=self.switch_gate(state).float()
        # Normalize within each available class before allocating class probability.
        # This prevents hundreds of attack targets from overwhelming a few switches.
        masses=torch.stack([torch.logsumexp(raw.masked_fill(~(mask&(classes==c)),-1e9),dim=1) for c in range(3)],dim=1)
        logits=raw-masses.gather(1,classes)+gate.gather(1,classes)
        logits=logits.masked_fill(~mask,-torch.inf)
        return torch.distributions.Categorical(logits=logits),self.value(state).squeeze(-1),state


def migrate_stage2(model,state):
    """Embed all old recurrent units in the first half of the larger network."""
    target=model.state_dict();old_h=state['value.weight'].shape[1];h=model.hidden
    if h<old_h:raise ValueError('Cannot shrink the source memory')
    with torch.no_grad():
        for name,value in target.items():
            if name.startswith('switch_gate.'):continue
            old=state[name]
            value.zero_()
            if name.startswith('memory.'):
                for gate in range(3):
                    if old.ndim==2:value[gate*h:gate*h+old_h,:old_h].copy_(old[gate*old_h:(gate+1)*old_h])
                    else:value[gate*h:gate*h+old_h].copy_(old[gate*old_h:(gate+1)*old_h])
            elif name=='score.0.weight':
                for block in range(3):value[:old_h,block*h:block*h+old_h].copy_(old[:,block*old_h:(block+1)*old_h])
            elif old.ndim==2:value[:old.shape[0],:old.shape[1]].copy_(old)
            else:value[:old.shape[0]].copy_(old)
        # Give added units nonzero inputs while keeping their outgoing old-head
        # connections zero. This preserves the source output and allows growth.
        for name in ('observation.0.weight','action.0.weight','score.0.weight'):
            target[name][old_h:].normal_(0,.01)
        for name in ('memory.weight_ih','memory.weight_hh'):
            for gate in range(3):target[name][gate*h+old_h:(gate+1)*h].normal_(0,.01)
        model.load_state_dict(target)


def gae_trajectory(trajectory,reward,gamma,lam,shaping_scale):
    """History-potential differences telescope; no reward is paid per switch."""
    advantage=0.
    for index in range(len(trajectory)-1,-1,-1):
        step=trajectory[index]
        terminal=index==len(trajectory)-1
        nxt=None if terminal else trajectory[index+1]
        elapsed=1 if terminal else max(0,nxt['turn']-step['turn'])
        discount=gamma**elapsed
        next_potential=0. if terminal else nxt['potential']
        shaped=(reward if terminal else 0.)+shaping_scale*(discount*next_potential-step['potential'])
        next_value=0. if terminal else nxt['value']
        delta=shaped+discount*next_value-step['value']
        advantage=delta+(0. if terminal else discount*lam*advantage)
        step['advantage']=advantage
        step['return']=advantage+step['value']
        step['shaped_reward']=shaped
