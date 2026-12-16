"""Render-based color quality checks, using only the Python standard library."""


def clipping_masks(source, images):
    if len(source)!=len(images):raise RuntimeError('색보정 표본 개수 불일치')
    masks=[[[],[]] for _ in range(3)]
    for frame,(original,graded) in enumerate(zip(source,images)):
        if len(original)!=len(graded):raise RuntimeError('계조 비교 프레임 크기 불일치')
        for index,(before,after) in enumerate(zip(original,graded)):
            if 8<=before<=247:
                if after<=1:masks[index%3][0].append((frame,index))
                elif after>=254:masks[index%3][1].append((frame,index))
    return masks


def clipping_counts(images,masks):
    return [[sum(images[f][i]<=1 if side==0 else images[f][i]>=254 for f,i in group)
             for side,group in enumerate(channel)] for channel in masks]


def counts(masks):
    return [[len(group) for group in channel] for channel in masks]


def sample_threshold(images):
    return max(24,sum(len(image) for image in images)//3//1000)


def quality(reference, output, source=None):
    if len(reference)!=len(output) or (source is not None and len(source)!=len(output)):
        raise RuntimeError('색보정 품질 표본 개수 불일치')
    changes=[0.,0.,0.];number=[0,0,0];new_clips=[0,0,0]
    black_change=[0.,0.,0.];black_pixels=0
    for frame,(before,after) in enumerate(zip(reference,output)):
        if len(before)!=len(after):raise RuntimeError('색보정 품질 표본 크기 불일치')
        original=source[frame] if source is not None else before
        if len(original)!=len(before) or len(before)%3:
            raise RuntimeError('색보정 품질 원본 프레임 크기 불일치')
        for index,(a,b) in enumerate(zip(before,after)):
            c=index%3
            if 30<=a<=200 and 8<=original[index]<=247:
                changes[c]+=abs(b-a);number[c]+=1
            eligible=8<=original[index]<=247 if source is not None else 2<=a<=253
            if 2<=a<=253 and eligible and (b<=1 or b>=254):new_clips[c]+=1
        for index in range(0,len(before),3):
            if max(original[index:index+3])<=2 and max(before[index:index+3])<=2:
                black_pixels+=1
                for c in range(3):black_change[c]+=max(0,after[index+c]-before[index+c])
    return dict(midtone_mean_absolute_delta=[a/max(1,n) for a,n in zip(changes,number)],
                midtone_samples=number,new_clipped_channels=new_clips,
                black_mean_lift=[v/max(1,black_pixels) for v in black_change],black_pixels=black_pixels)


def quality_failures(measured, threshold, midtone_limit=20., black_limit=2.):
    return [c for c in range(3) if measured['midtone_mean_absolute_delta'][c]>midtone_limit
            or measured['new_clipped_channels'][c]>threshold
            or (measured['black_pixels']>=64 and measured['black_mean_lift'][c]>black_limit)]


def residual(counts_after,before,active):
    return sum(counts_after[c][s]/max(1,before[c][s]) for c in range(3) for s in range(2) if active[c][s])


def detail_groups(source,auto,final,masks=None):
    masks=clipping_masks(source,auto) if masks is None else masks
    after=clipping_counts(final,masks);groups=[]
    for channel in range(3):
        for side in range(2):
            pairs=masks[channel][side];detail=False
            for code in ((0,1) if side==0 else (254,255)):
                ids=[(f,i) for f,i in pairs if auto[f][i]==code]
                if len(ids)<8:continue
                before_values=[source[f][i] for f,i in ids];values=[final[f][i] for f,i in ids]
                if max(before_values)-min(before_values)>=4 and max(values)-min(values)>=3:detail=True
            groups.append(dict(channel='RGB'[channel],region=('shadows','highlights')[side],
                               before=len(pairs),after=after[channel][side],detail_recovered=detail))
    return groups


def audit(source,auto,final):
    initial=clipping_masks(source,auto);last=clipping_masks(source,final)
    before=counts(initial);after=counts(last);threshold=sample_threshold(source)
    introduced=[];remaining=[]
    for c in range(3):
        original_ids=set(initial[c][0]+initial[c][1])
        introduced.append([sum(pair not in original_ids for pair in group) for group in last[c]])
        for s in range(2):
            # Keep the pre-existing 90% recovery requirement for significant
            # Auto Color clipping. Separately detect newly clipped regions.
            significant_before=before[c][s]>=threshold
            if ((significant_before and after[c][s]>max(4,before[c][s]*.1))
                    or (not significant_before and after[c][s]>threshold)):
                remaining.append(dict(channel='RGB'[c],region=('shadows','highlights')[s],
                                      before=before[c][s],after=after[c][s]))
    return dict(before=before,after=after,remaining_from_auto=clipping_counts(final,initial),
                introduced_by_node2=introduced,unresolved=remaining,threshold=threshold,
                source_boundary_channel_samples=sum(v<=1 or v>=254 for im in source for v in im),
                sample_channel_values=sum(len(im) for im in source),quality=quality(auto,final,source),
                groups=detail_groups(source,auto,final,initial),
                stage='final_after_rgb_and_skin_hue',source_margin=[8,247],
                warning_criteria=dict(remaining_fraction=.1,residual_floor=4,new_region_threshold=threshold))
