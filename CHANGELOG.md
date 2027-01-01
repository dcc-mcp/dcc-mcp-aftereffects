# Changelog

All notable changes to this project will be documented in this file.

## [0.14.0](https://github.com/dcc-mcp/dcc-mcp-aftereffects/compare/v0.13.0...v0.14.0) (2027-01-01)


### Features

* **layers:** extend update_layer_structure and add duplicate_layer/remove_layer ([6e7c4dc](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/6e7c4dca151306076d96314b46ad7570bb53e415))


### Bug Fixes

* **layers:** enforce M1b project guard, lock-state checks, strict remove readback, and corrupt payload handling ([078a10a](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/078a10a4996b7a673b2fee3e01f096cbdb52fd6b))
* **layers:** validate raw enabled/locked booleans on update_layer_structure readback ([#86](https://github.com/dcc-mcp/dcc-mcp-aftereffects/issues/86)) ([b5a27bd](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/b5a27bd225acc5348ac56dd0773b3abc278f8147))
* **layers:** validate raw locked/numLayers before SDK coercion and catch OverflowError ([c7794fc](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/c7794fc1ea960951ea879c61ff4f2743976b3bb4))

## [0.13.0](https://github.com/dcc-mcp/dcc-mcp-aftereffects/compare/v0.12.0...v0.13.0) (2027-01-01)


### Features

* **project:** align adobepy 0.23.0 and expose project/footage readback metadata ([#81](https://github.com/dcc-mcp/dcc-mcp-aftereffects/issues/81)) ([d33daf2](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/d33daf2a095699006b816c8fa3bfe04cf5966e52))


### Bug Fixes

* **layers:** validate composite update_layer inputs, move target, and curve capability before writes ([#78](https://github.com/dcc-mcp/dcc-mcp-aftereffects/issues/78)) ([1be71f4](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/1be71f46bf305536b3d076491fa26eb927164cd9))

## [0.12.0](https://github.com/dcc-mcp/dcc-mcp-aftereffects/compare/v0.11.0...v0.12.0) (2026-12-28)


### Features

* **aftereffects:** expose native font discovery and style-only text updates ([1160dce](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/1160dce3b82602248c8a862c8ebfbca2d65d51f4))
* **layers:** add layer creation, 3D and parenting by stable ID ([193e536](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/193e53603d6eb1c5c0668eed0c73bbe6268e98ea))
* **layers:** add layer creation, 3D and parenting by stable ID ([19c09f8](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/19c09f8812295200019f7574b39330b67c8e6cc4)), closes [#63](https://github.com/dcc-mcp/dcc-mcp-aftereffects/issues/63)
* **layers:** read and edit transform keyframes with interpolation and temporal ease ([#67](https://github.com/dcc-mcp/dcc-mcp-aftereffects/issues/67)) ([1b6887d](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/1b6887d5aec8e0943b6e79b2ef842bc81ccac423))


### Bug Fixes

* **aftereffects:** pair adapter with published AdobePy 0.19 ([#71](https://github.com/dcc-mcp/dcc-mcp-aftereffects/issues/71)) ([4fc0206](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/4fc0206db2ba3483790cf21592f897be7c7629e3))
* **aftereffects:** reject style-only layer updates without text ([3850873](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/3850873294496e6fbfaa69abb3c91360648ed5d8))
* **attach:** match signed AE build numbers and Windows broker paths ([2f029bc](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/2f029bca8b545134ea13ea3a68826992d623d850)), closes [#64](https://github.com/dcc-mcp/dcc-mcp-aftereffects/issues/64)
* **attach:** verify signed AE build suffixes and Windows broker paths ([1221bbd](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/1221bbdae8f6f55f35165d7e541f302812bafa43))
* **deps:** pair After Effects with AdobePy 0.18.0 ([51009c2](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/51009c20416877ca532728c6f3acd03c218fdafb))
* **deps:** pair After Effects with AdobePy 0.18.0 and its audited CEP payload ([b1d4d69](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/b1d4d697a1783910c8b334182338eb8c61e00f38)), closes [#61](https://github.com/dcc-mcp/dcc-mcp-aftereffects/issues/61)
* **project:** position generated motion intro text on separate lines ([416c9a6](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/416c9a69c3f26085e5af14d4bf2f22a293d3dc3d))
* **project:** position generated motion intro text on separate lines ([cc90d85](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/cc90d85a4d3adaf12a311b19915684cd45c517b7))
* **project:** reject nonpositive composition duration and frame rate before host access ([#75](https://github.com/dcc-mcp/dcc-mcp-aftereffects/issues/75)) ([fd9ccd6](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/fd9ccd60d0fcb128f268db189d4517244ca0b3f1))
* **readiness:** recheck signed AE evidence for Windows build suffixes ([43bae55](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/43bae55e4f339be6ab937dbdce6c8b8530f72599))
* **readiness:** require the pinned AdobePy version in runtime receipts ([37c32ea](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/37c32ea50da199add477b0c066ba89fa90038b55))
* reject unsupported style-only text updates ([2acb81e](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/2acb81ecfcc206c095b9e0659a348480183f9b58))
* **upgrade:** bind an explicit After Effects PID and verify a new CEP connection ([9c0b06b](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/9c0b06b727edb71affa093f9bcc3d194d8b59d89))
* **upgrade:** reject CEP connections returned at or after the deadline ([f7c6b90](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/f7c6b90583f28f803f031c6d9214ad3c0b9e5803))


### Documentation

* refresh the generated DCC Buddy host matrix pointer ([#59](https://github.com/dcc-mcp/dcc-mcp-aftereffects/issues/59)) ([d03c0c7](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/d03c0c7176d3a83c432d25c7ba416874cccd352b))

## [0.11.0](https://github.com/dcc-mcp/dcc-mcp-aftereffects/compare/v0.10.0...v0.11.0) (2026-12-25)


### Features

* **attach:** bind manual-launch After Effects host identity to receipted bridge ([2a86cbd](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/2a86cbd89adb99cb900259dadd3885f2609237c0))
* **attach:** bind manual-launch After Effects host identity to receipted bridge ([6e5f943](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/6e5f943fe99b43a065f0c7c852376f4051396bcc))


### Documentation

* address PR review comments on CLI install and sidecar startup ([8a37ff4](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/8a37ff4cea90f2c530246a20c96d34f0bac8b439))
* finish dccmcp CLI doc migration and precondition wording ([3a777b6](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/3a777b60759ee3a93764c75ec0a7407dd79c26c2))
* finish dccmcp CLI doc migration and precondition wording ([2e399b8](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/2e399b80c4ec14dbcb4de1dbd6697353b2198709))

## [0.10.0](https://github.com/dcc-mcp/dcc-mcp-aftereffects/compare/v0.9.1...v0.10.0) (2026-12-23)


### Features

* **after-effects:** export a verified composition frame as PNG ([#51](https://github.com/dcc-mcp/dcc-mcp-aftereffects/issues/51)) ([8e552b8](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/8e552b872062ac42c2d8e144a309628cf202b264))


### Bug Fixes

* **after-effects:** harden create_motion_intro render safety ([#53](https://github.com/dcc-mcp/dcc-mcp-aftereffects/issues/53)) ([1091b42](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/1091b42463a6e047dcfe1e86fe29a111540c5394))
* **after-effects:** make motion intro render safe ([13373d9](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/13373d97d1cbd2dd164cf357200b1f86386d0a3e))
* **ci:** use the shared VX 0.9.40 toolchain workflow ([c63c4dc](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/c63c4dc54cad77d55d2d4a63b3a06ae0a0a708fd))
* **ci:** use the shared VX 0.9.40 toolchain workflow ([c4ef4cb](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/c4ef4cb0d83170eadddf41cbc3cf0ee33981ebe0))
* **skills:** forward kwargs into action_result operation lambda ([ad1dfe4](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/ad1dfe4a070cc4c459fc451d4aff767cf9a3aee0))
* **skills:** forward kwargs into action_result operation lambda ([#50](https://github.com/dcc-mcp/dcc-mcp-aftereffects/issues/50)) ([47ac317](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/47ac317339f6b9eeae2b5a9f7e03fc2b5ca556c1))

## [0.9.1](https://github.com/dcc-mcp/dcc-mcp-aftereffects/compare/v0.9.0...v0.9.1) (2026-12-18)


### Documentation

* refresh After Effects CLI guidance ([3615af9](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/3615af977b67c9791af812efa7a0f50bde07a857))
* refresh After Effects CLI guidance ([3c43108](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/3c43108d987b1c2a5384b07a669fa14825702ffb))

## [0.9.0](https://github.com/dcc-mcp/dcc-mcp-aftereffects/compare/v0.8.0...v0.9.0) (2026-12-15)


### Features

* refresh DCC Buddy branding for After Effects ([7eed2dc](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/7eed2dccd12a36d22f55ad586f550ed529649a21))
* refresh DCC Buddy branding for After Effects ([5cc2563](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/5cc25631e4eace9591aa2ec3d81652ed00a5323d))
* **ux:** surface broker connection rejection reason on readiness failures ([852b9a7](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/852b9a74bdecfee348dd1521da9cad4ede916a2b))
* **ux:** surface broker connection rejection reason on readiness failures ([fec27e9](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/fec27e9913100cacc4afc8257996a7848f3fd32f))


### Bug Fixes

* **deps:** pair adapter with adobepy 0.14.2 for CEP identity ([e5ea88c](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/e5ea88cce30c16f8967a556b2a9f16ed67a054b2))
* **deps:** pair adapter with adobepy 0.14.2 for CEP identity ([e3bc84e](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/e3bc84eded63d731a3078ca23e91c8714607b7e1))
* **install:** apply receipt ownership checks to runtime binding ([4ece96a](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/4ece96afe8458ba8b482e3144c6f9056fa91d5ee))
* **install:** preserve venv symlink path for --python interpreter ([#45](https://github.com/dcc-mcp/dcc-mcp-aftereffects/issues/45)) ([727768e](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/727768ef7f370ab2d1a6d4f78ba11566d829d445))
* **install:** require selected CLI digests for same-version receipts ([45e6c8c](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/45e6c8c400ea01b209a749472898558dc4433d67))
* **install:** validate owned receipts on upgrade and gate readiness ([9d110de](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/9d110de78fcae38f212b55af97cb8b6c1d7536a8))
* **install:** verify migrated receipts and harden server readiness ([2b8b2ac](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/2b8b2acc21fccae7312e212fc01c78681bb0e139))
* require dcc-mcp-core 0.22.2 for the shared registry ([#43](https://github.com/dcc-mcp/dcc-mcp-aftereffects/issues/43)) ([f6be540](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/f6be5407e4eb55d222b7ba0677490dce548e615d))
* support verified After Effects executable locations ([#36](https://github.com/dcc-mcp/dcc-mcp-aftereffects/issues/36)) ([548db46](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/548db46e133d8ac0cd90ed749b5eb2d1767b3592))
* **ux:** replace blacklist with strict allowlist for broker rejection text ([56242b9](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/56242b97d024044bca8a8595877c478915f4a858))


### Documentation

* refresh the generated DCC-MCP host matrix pointer ([#39](https://github.com/dcc-mcp/dcc-mcp-aftereffects/issues/39)) ([d31abc0](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/d31abc0f6015543707b20fc816a87c5cbe849bdc))

## [0.8.0](https://github.com/dcc-mcp/dcc-mcp-aftereffects/compare/v0.7.3...v0.8.0) (2026-10-28)


### Features

* resolve active comp and selected layer by default ([c60aaa2](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/c60aaa205475813005dee71fefee75d5de1d0a41))


### Bug Fixes

* **install:** encode Windows host path as Base64 to block PowerShell injection ([638439e](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/638439e9a77d4c0e2596a1a22a60f19e9f1fa484))
* **install:** pass host path inline and decode the Windows probe as UTF-8 ([848be33](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/848be3354b3cc04aa747bb347da1b93d89b09fbb))


### Documentation

* refresh the generated DCC-MCP host matrix pointer ([9faa61a](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/9faa61a98809269eed2cd4683b1efd03411014db))

## [0.7.3](https://github.com/dcc-mcp/dcc-mcp-aftereffects/compare/v0.7.2...v0.7.3) (2026-10-18)


### Bug Fixes

* **deps:** pair adapter with adobepy 0.12.0 ([#28](https://github.com/dcc-mcp/dcc-mcp-aftereffects/issues/28)) ([31d57b5](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/31d57b57ce9c8ff910c5ad0c47d24fa38cbb629b))

## [0.7.2](https://github.com/dcc-mcp/dcc-mcp-aftereffects/compare/v0.7.1...v0.7.2) (2026-10-14)


### Documentation

* refresh the generated DCC-MCP host matrix pointer ([f76d9dd](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/f76d9ddf5063557cca6ca74ceebb415faf8e1d99))
* refresh the generated DCC-MCP host matrix pointer ([#25](https://github.com/dcc-mcp/dcc-mcp-aftereffects/issues/25)) ([f33a246](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/f33a2461732344993e0baaa3ddb48c3f1f550bcb))

## [0.7.1](https://github.com/dcc-mcp/dcc-mcp-aftereffects/compare/v0.7.0...v0.7.1) (2026-10-09)


### Bug Fixes

* bind install mutations to verified identities ([cbf84b4](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/cbf84b45d0132b08b9dadefabece36233eacd10f))
* bind install targets to exact objects ([9bdae7e](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/9bdae7e11261d83af99f6d0cfa70df71330ec96d))
* bind install transaction identities ([a355023](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/a35502328a88f0ebb0dafd089c546c6251457feb))
* bind installer package and process identities ([66277de](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/66277de7193ca7784cc6338deb6ece70f87185c5))
* bind Windows trust to helper identity ([8615142](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/8615142c2cdb24b291a652bc4a1ba40112d962e6))
* **ci:** anchor release identity on the tag, not github.sha ([#23](https://github.com/dcc-mcp/dcc-mcp-aftereffects/issues/23)) ([ae3ee2f](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/ae3ee2f408c67499aaa864f6049a05424688517b))
* close install transaction races ([c520cad](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/c520cadfb285c114b8d1deaafe3f716a11399bd3))
* emit the Install SOP report schema version, not the artifact revision ([2c28c40](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/2c28c40ec53479ce119b8e93c6344e4d5ea98796))
* harden install attestation transactions ([432cd87](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/432cd87682c143329e3f3fc5176bccdbb6e64329))
* preserve install rollback ownership ([d99723c](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/d99723c0dbf9d841a6ab837771de0c17a1e7a1d6))
* require exact host attestation recapture ([9b69edc](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/9b69edc75082c920e15ac0f5882085432918d588))
* retain exact install object leases ([754778c](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/754778c25562d3a5e6fd282f4d45c20d6e6fa19f))
* retain payload ownership through deletion ([4934040](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/49340408df31feac621b94751df883719948c559))
* retain payload ownership through transactions ([78c75d3](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/78c75d3bfafbcefeafc152d11ef03716f9864811))
* stabilize POSIX mutation root identity ([4824628](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/4824628a0e24ee8666ac4f587af82bbcbe95e1bd))


### Documentation

* document Adobe debug bridge links ([#20](https://github.com/dcc-mcp/dcc-mcp-aftereffects/issues/20)) ([38a0b20](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/38a0b2048e4d8df251d143c1fd3dcef40abb9636))
* **readme:** add the generated DCC-MCP host matrix pointer ([0ebe7a1](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/0ebe7a156fde5b17c2a470a1e9516b69c885ba5a))

## [0.7.0](https://github.com/dcc-mcp/dcc-mcp-aftereffects/compare/v0.6.0...v0.7.0) (2026-08-25)


### Features

* add After Effects install lifecycle ([ec34da3](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/ec34da38abbc3e28bd2a3f750dc136a54680c2cb))


### Bug Fixes

* attest Windows signature helper ([b54e648](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/b54e6481d439e54e6d5646610ce493092bc43f60))
* close After Effects install trust gaps ([ff3c17a](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/ff3c17ae3327c27f906f30516aab070cff21c594))
* harden After Effects install lifecycle ([05841c4](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/05841c4d65f667a4bc6d82ef4fae30c00aa770fc))
* harden After Effects install recovery ([753cc53](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/753cc53ac0b2a24c2e99fa60fae3e53f22d9ad46))

## [0.6.0](https://github.com/dcc-mcp/dcc-mcp-aftereffects/compare/v0.5.0...v0.6.0) (2026-08-11)


### Features

* complete After Effects production adapter ([#12](https://github.com/dcc-mcp/dcc-mcp-aftereffects/issues/12)) ([8c7d048](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/8c7d0486e7a5ca18092e9c935d0afd8738fe583c))


### Documentation

* align agent workflow and branding ([e5d4553](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/e5d45530ae1e25339b9cba72913cc1726c674391))
* document CLI install and updates ([2def143](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/2def143b6d6ddccaeb9e898b2e9146d18116135a))

## [0.5.0](https://github.com/dcc-mcp/dcc-mcp-aftereffects/compare/v0.4.1...v0.5.0) (2026-07-16)


### Features

* default adapter instances to dynamic ports ([#8](https://github.com/dcc-mcp/dcc-mcp-aftereffects/issues/8)) ([baf847e](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/baf847e8c296787aba8d126799cff5b9d67dccae))

## [0.4.1](https://github.com/dcc-mcp/dcc-mcp-aftereffects/compare/v0.4.0...v0.4.1) (2026-07-14)


### Bug Fixes

* verify rendered intro output ([#6](https://github.com/dcc-mcp/dcc-mcp-aftereffects/issues/6)) ([fcc4ad8](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/fcc4ad8cbd0561375269544656b0cacb05844f34))

## [0.4.0](https://github.com/dcc-mcp/dcc-mcp-aftereffects/compare/v0.3.0...v0.4.0) (2026-07-14)


### Features

* add stock footage to motion intros ([#4](https://github.com/dcc-mcp/dcc-mcp-aftereffects/issues/4)) ([37e70aa](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/37e70aa43c26dcdbdfa6d4c5f242eb835229ec03))

## [0.3.0](https://github.com/dcc-mcp/dcc-mcp-aftereffects/compare/v0.2.0...v0.3.0) (2026-07-14)


### Features

* use shared adobepy runtime ([#2](https://github.com/dcc-mcp/dcc-mcp-aftereffects/issues/2)) ([0d23c9e](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/0d23c9eabf935fd1cee953ebce11688e0a3e902b))

## [0.2.0](https://github.com/dcc-mcp/dcc-mcp-aftereffects/compare/v0.1.0...v0.2.0) (2026-07-14)


### Features

* add After Effects MCP adapter ([5c0d65b](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/5c0d65be4b3771158b7c2218aabc85f86655d59b))


### Bug Fixes

* parse release manifest in version test ([332a385](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/332a3857777234b8cd8975188335925f302dc3f4))
* use valid CI expression syntax ([ade0c0a](https://github.com/dcc-mcp/dcc-mcp-aftereffects/commit/ade0c0ad1140eb1eeaaefed27c9a8df66a956809))

## [0.1.0] - 2026-07-14

### Added

- Initial After Effects MCP adapter with CEP bridge and typed project tools.
